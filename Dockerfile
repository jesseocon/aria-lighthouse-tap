# Lighthouse connector image for aria-runner: Chromium, the tap, Meltano, dbt.
#
#   docker build -t aria-connector-lighthouse .
#
# Cloud Run Job: python -m aria_connector_sdk execute --run-id <id>   (default command; the run API harness)
#
# Sessions arrive at run time from Cloud Storage; none are baked in.
#
# The image installs the aria-connector-sdk version aria-connector-sdk.version pins, from its
# wheel in sdk-dist/, and nothing from aria-runner. Fetch the wheel before `gcloud builds submit`
# (.gcloudignore uploads sdk-dist/):
#
#   v=$(cat aria-connector-sdk.version); mkdir -p sdk-dist
#   gcloud storage cp gs://aria-staging-gn-releases/sdk/aria_connector_sdk-$v-py3-none-any.whl sdk-dist/
#
# (aria-runner's deploy/release/sdk.sh fetch does the same), or build it from a checkout:
# `uv build --wheel ../aria-runner/packages/aria-connector-sdk -o sdk-dist`.

FROM python:3.12-slim-bookworm AS build

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    MELTANO_PROJECT_ROOT=/app/lighthouse \
    MELTANO_SEND_ANONYMOUS_USAGE_STATS=false \
    PATH=/app/lighthouse/.venv/bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates xvfb xauth libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install uv==0.13.0 \
    && useradd --create-home --uid 10001 runner

WORKDIR /app/lighthouse
COPY pyproject.toml uv.lock meltano.yml README.md ./
COPY constraints ./constraints
COPY packages ./packages
COPY transform ./transform
COPY config ./config

# Exactly as locked: uv.lock for this venv; constraints/ for the meltano plugin venvs. This project's
# packages install with the SDK below.
RUN uv sync --frozen --no-dev --no-install-local \
    && playwright install --with-deps chromium \
    && patchright install chrome \
    && meltano install \
    && .meltano/extractors/tap-lighthouse/venv/bin/playwright install chromium \
    && meltano --environment=development invoke dbt-bigquery:deps \
    && chown -R runner:runner /app/lighthouse /ms-playwright

# The pinned aria-connector-sdk wheel and nothing from aria-runner (so a control plane release
# never changes the image). Its dependencies, browser extra included, are already installed
# from uv.lock; --no-install-package skips the lock's path source (../aria-runner), which this
# image doesn't have, and the wheel goes in without resolving anything again.
COPY --chown=runner:runner aria-connector-sdk.version ./
COPY --chown=runner:runner sdk-dist ./sdk-dist
RUN v=$(tr -d '[:space:]' < aria-connector-sdk.version) \
    && test -f "sdk-dist/aria_connector_sdk-${v}-py3-none-any.whl" \
    && uv sync --frozen --no-dev --no-install-package aria-connector-sdk \
    && uv pip install --python .venv/bin/python --no-deps "sdk-dist/aria_connector_sdk-${v}-py3-none-any.whl" \
    && rm -rf sdk-dist \
    && python -c "import aria_connector_sdk as s, sys; sys.exit(s.__version__ != sys.argv[1])" "$v" \
    && python -c "import patchright, playwright, lighthouse_connector, tap_lighthouse" \
    && python -m aria_connector_sdk connectors export lighthouse --out /app/lighthouse/connector-manifest.json \
    && ! python -c "import aria_runner" 2>/dev/null

COPY docker/entrypoint.sh /usr/local/bin/lighthouse-entrypoint
RUN chmod 755 /usr/local/bin/lighthouse-entrypoint

USER runner

# The entrypoint starts a virtual display so Chromium stays headed on Cloud Run.
ENTRYPOINT ["/usr/local/bin/lighthouse-entrypoint"]
CMD ["execute"]
