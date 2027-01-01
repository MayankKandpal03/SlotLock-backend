FROM python:3.13-slim AS dependencies
WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache

FROM python:3.13-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --from=dependencies /app/.venv ./.venv
COPY src/ ./src/
COPY alembic.ini ./
COPY alembic/ ./alembic/

USER 10001:10001
EXPOSE 8000
# Run alembic upgrade head once in Railway's pre-deploy step.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --proxy-headers --no-access-log"]
