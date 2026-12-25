# CrowdRaise AI service (FastAPI + uvicorn). Build context: apps/ai, plus the named context `schemas` = packages/schemas
# (docker buildx --build-context schemas=../../packages/schemas, or compose `additional_contexts`).

# --- build: resolve and install locked runtime dependencies into /app/.venv ---
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# The chunker's tokenizer file is downloaded once here, so indexing needs no outbound network at run time.
RUN TIKTOKEN_CACHE_DIR=/app/tiktoken /app/.venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

# --- runtime: venv + source only; files stay root-owned (read-only to the app user), process runs as uid 10001 ---
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    SCHEMAS_DIR=/app/schemas \
    PROMPTS_DIR=/app/prompts \
    TIKTOKEN_CACHE_DIR=/app/tiktoken
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/tiktoken /app/tiktoken
COPY app ./app
COPY prompts ./prompts
COPY --from=schemas . /app/schemas
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
