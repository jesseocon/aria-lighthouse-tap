# Lighthouse connector image for aria-runner: Chromium, the tap, Meltano, dbt.
#
#   docker build --build-arg ARIA_RUNNER_IMAGE=aria-runner:latest -t aria-connector-lighthouse .
#
# ARIA_RUNNER_IMAGE is the control-plane image; its source pins the runner version here.
#
# Cloud Run Job: python -m aria_runner execute --run-id <id>   (default command; HARNESS=sdk: python -m aria_connector_sdk)
#
# Sessions arrive at run time from Cloud Storage; none are baked in.

ARG ARIA_RUNNER_IMAGE=aria-runner:latest
# What runs the run: "runner" (the default; what cloudbuild.yaml builds) installs the whole aria-runner
# (the "runner" extra), whose harness runs on the database or the run API as the control plane launches
# it; "sdk" installs aria-connector-sdk only (the run API harness, no control plane in the image): only
# for connectors in the control plane's run_api_connectors. Both copy /app/packages from the runner
# image, so it must be aria-runner 0.2.69 or later (aria-runner #260).
ARG HARNESS=runner
FROM ${ARIA_RUNNER_IMAGE} AS aria-runner

FROM python:3.12-slim-bookworm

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

COPY --from=aria-runner /app/pyproject.toml /app/README.md /app/aria-runner/
COPY --from=aria-runner /app/src /app/aria-runner/src
COPY --from=aria-runner /app/packages /app/aria-runner/packages

WORKDIR /app/lighthouse
COPY pyproject.toml uv.lock meltano.yml README.md ./
COPY constraints ./constraints
COPY packages ./packages
COPY transform ./transform
COPY config ./config

ARG HARNESS
ENV ARIA_IMAGE_HARNESS=${HARNESS}
# Exactly as locked: uv.lock for this venv; constraints/ for the meltano plugin venvs.
RUN harness=aria_runner extra="--extra runner" \
    && if [ "$ARIA_IMAGE_HARNESS" = sdk ]; then harness=aria_connector_sdk extra=""; \
       elif [ "$ARIA_IMAGE_HARNESS" != runner ]; then echo "HARNESS must be runner or sdk" >&2; exit 1; fi \
    && uv sync --frozen --no-dev $extra \
    && playwright install --with-deps chromium \
    && patchright install chrome \
    && meltano install \
    && .meltano/extractors/tap-lighthouse/venv/bin/playwright install chromium \
    && meltano --environment=development invoke dbt-bigquery:deps \
    && python -m $harness connectors export lighthouse --out /app/lighthouse/connector-manifest.json \
    && { [ "$harness" = aria_runner ] || ! python -c "import aria_runner" 2>/dev/null; } \
    && chown -R runner:runner /app/lighthouse /ms-playwright

COPY docker/entrypoint.sh /usr/local/bin/lighthouse-entrypoint
RUN chmod 755 /usr/local/bin/lighthouse-entrypoint

USER runner

# The entrypoint starts a virtual display so Chromium stays headed on Cloud Run.
ENTRYPOINT ["/usr/local/bin/lighthouse-entrypoint"]
CMD ["execute"]
