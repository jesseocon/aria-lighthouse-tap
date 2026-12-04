# Lighthouse connector image for aria-runner: Chromium, the tap, Meltano, dbt.
#
#   docker build --build-arg ARIA_RUNNER_IMAGE=aria-runner:latest -t aria-connector-lighthouse .
#
# ARIA_RUNNER_IMAGE is the control-plane image; its source pins the runner version here.
#
# Cloud Run Job: python -m aria_runner execute --run-id <id>   (default command; HARNESS=sdk: python -m aria_connector_sdk)
#
# Sessions arrive at run time from Cloud Storage; none are baked in.
#
# HARNESS=sdk images install the aria-connector-sdk version aria-connector-sdk.version pins, from its
# wheel in sdk-dist/, and never use the runner image. Fetch the wheel before `gcloud builds submit`
# (.gcloudignore uploads sdk-dist/):
#
#   v=$(cat aria-connector-sdk.version); mkdir -p sdk-dist
#   gcloud storage cp gs://aria-staging-gn-releases/sdk/aria_connector_sdk-$v-py3-none-any.whl sdk-dist/
#
# (aria-runner's deploy/release/sdk.sh fetch does the same), or build it from a checkout:
# `uv build --wheel ../aria-runner/packages/aria-connector-sdk -o sdk-dist`.

ARG ARIA_RUNNER_IMAGE=aria-runner:latest
# What runs the run: "runner" (the default) installs the whole aria-runner (the "runner" extra) from the
# runner image, whose harness runs on the database or the run API as the control plane launches it;
# "sdk" installs the pinned aria-connector-sdk only (the run API harness, no control plane in the image,
# no runner image in the build): only for connectors in the control plane's run_api_connectors.
ARG HARNESS=runner
FROM ${ARIA_RUNNER_IMAGE} AS aria-runner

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

ARG HARNESS
ENV ARIA_IMAGE_HARNESS=${HARNESS}
# Exactly as locked: uv.lock for this venv; constraints/ for the meltano plugin venvs. This project's
# packages install with the harness below.
RUN uv sync --frozen --no-dev --no-install-local $([ "$ARIA_IMAGE_HARNESS" = sdk ] || echo --extra runner) \
    && playwright install --with-deps chromium \
    && patchright install chrome \
    && meltano install \
    && .meltano/extractors/tap-lighthouse/venv/bin/playwright install chromium \
    && meltano --environment=development invoke dbt-bigquery:deps \
    && chown -R runner:runner /app/lighthouse /ms-playwright

# HARNESS=runner: the whole aria-runner (it ships aria_connector_sdk too), from the runner image.
FROM build AS harness-runner
COPY --from=aria-runner /app/pyproject.toml /app/README.md /app/aria-runner/
COPY --from=aria-runner /app/src /app/aria-runner/src
COPY --from=aria-runner /app/packages /app/aria-runner/packages
RUN uv sync --frozen --no-dev --extra runner \
    && python -m aria_runner connectors export lighthouse --out /app/lighthouse/connector-manifest.json

# HARNESS=sdk: the pinned aria-connector-sdk wheel and nothing from the runner image (so a control
# plane release never changes it). Its dependencies, browser extra included, are already installed
# from uv.lock; --no-install-package skips the lock's path source (../aria-runner), which this
# image doesn't have, and the wheel goes in without resolving anything again.
FROM build AS harness-sdk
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

FROM harness-${HARNESS}

COPY docker/entrypoint.sh /usr/local/bin/lighthouse-entrypoint
RUN chmod 755 /usr/local/bin/lighthouse-entrypoint

USER runner

# The entrypoint starts a virtual display so Chromium stays headed on Cloud Run.
ENTRYPOINT ["/usr/local/bin/lighthouse-entrypoint"]
CMD ["execute"]
