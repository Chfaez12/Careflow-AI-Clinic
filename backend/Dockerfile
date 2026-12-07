# syntax=docker/dockerfile:1
# CareFlow API (FastAPI). Build:  docker build -t careflow-api backend
ARG PYTHON_VERSION=3.12
FROM ghcr.io/astral-sh/uv:python${PYTHON_VERSION}-bookworm-slim AS base
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# --- Build stage: install locked dependencies into /app/.venv ---
FROM base AS build
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Dependencies only (the app runs from /app/app, it isn't installed as a package).
RUN uv sync --locked --no-dev --no-install-project
COPY . .

# --- Runtime stage ---
FROM base
ARG UID=10001
RUN adduser --disabled-password --gecos "" --home /app --shell /sbin/nologin --uid "${UID}" appuser
COPY --from=build --chown=appuser:appuser /app /app
WORKDIR /app
USER appuser
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT', '8000') + '/health', timeout=4)" || exit 1

# Migrate, then run ONE worker: rate limits, live messages and the no-show sweeper
# live in this process. --proxy-headers: the real client IP when behind Nginx.
# PORT is set by hosts such as Railway; 8000 otherwise.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips '*'"]
