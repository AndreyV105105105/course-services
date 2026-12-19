FROM python:3.12-slim AS builder

WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=150 uv sync --frozen --no-dev --no-install-project --link-mode=copy

FROM python:3.12-slim AS runtime

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --gid 10001 course && \
    useradd --uid 10001 --gid course --create-home course
COPY --from=builder /app/.venv .venv
COPY alembic.ini log-config.yaml openapi.yaml ./
COPY migrations/ migrations/
COPY src/ src/
COPY scripts/artifact_server.py scripts/

USER course
EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
