# One image for the whole public demo: Refill (dashboard, funnel), SMS and call services, and the public site.
# Build context is the repo root:  docker compose -f deploy/docker-compose.yml build
# Each project keeps its own locked virtualenv (uv.lock), exactly like on the laptop.
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /bin/

# libgomp1: LightGBM (forecast models). curl: health checks and the first-start funnel run.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 curl ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3.12 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Tashkent

WORKDIR /app

# 1) dependencies only (cached until a pyproject.toml or uv.lock changes)
COPY refill/pyproject.toml refill/uv.lock refill/
COPY outreach_sms/pyproject.toml outreach_sms/uv.lock outreach_sms/
COPY outreach_call/pyproject.toml outreach_call/uv.lock outreach_call/
COPY site/pyproject.toml site/uv.lock site/
RUN cd /app/refill && uv sync --frozen --no-dev --no-install-project \
 && cd /app/outreach_sms && uv sync --frozen --no-dev --no-install-project \
 && cd /app/outreach_call && uv sync --frozen --no-dev --no-install-project --extra free-tts \
 && cd /app/site && uv sync --frozen --no-dev --no-install-project

# 2) the code
COPY refill/ /app/refill/
COPY outreach_sms/ /app/outreach_sms/
COPY outreach_call/ /app/outreach_call/
COPY site/ /app/site/
COPY deploy/refill-entrypoint.sh deploy/app-entrypoint.sh /app/deploy/
COPY docs/ /app/docs/
RUN cd /app/refill && uv sync --frozen --no-dev \
 && cd /app/outreach_sms && uv sync --frozen --no-dev \
 && cd /app/outreach_call && uv sync --frozen --no-dev --extra free-tts \
 && cd /app/site && uv sync --frozen --no-dev \
 && chmod +x /app/deploy/refill-entrypoint.sh /app/deploy/app-entrypoint.sh \
 && useradd --system --uid 10001 --home /app refill \
 && mkdir -p /data/refill /data/sms /data/call /data/site /data/app \
 && chown -R refill /data

USER refill
# the app folders stay read-only for the app user; caches go to /tmp, data to the /data volumes
ENV HOME=/tmp
