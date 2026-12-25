# CrowdRaise shared PoC runtime (FastAPI + uvicorn).
# Build context: apps/poc-runtime, plus named contexts `poc_spec` = packages/poc-spec and `poc_web` = apps/poc-web.

FROM node:22-alpine AS web_build
WORKDIR /app/apps/poc-web
COPY --from=poc_web package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=poc_web . .
RUN npm run build

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app/apps/poc-runtime
COPY --from=poc_spec . /app/packages/poc-spec
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/packages/poc-spec /app/packages/poc-spec
COPY --from=web_build /app/apps/poc-web/dist /app/poc-web-dist
COPY app ./app
ENV POC_WEB_DIST_DIR=/app/poc-web-dist
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
