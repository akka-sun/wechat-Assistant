FROM ghcr.io/astral-sh/uv:0.8.3@sha256:ef11ed817e6a5385c02cd49fdcc99c23d02426088252a8eace6b6e6a2a511f36 AS uv

FROM python:3.11.13-slim@sha256:9bffe4353b925a1656688797ebc68f9c525e79b1d377a764d232182a519eeec4

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    PATH="/app/.venv/bin:${PATH}"

WORKDIR /app

COPY --from=uv /uv /uvx /bin/

COPY pyproject.toml uv.lock alembic.ini ./
COPY alembic ./alembic
COPY src ./src
COPY tests ./tests
COPY evals ./evals

RUN uv sync --frozen --extra dev --extra observability \
    && sed -i 's|localhost:54329|postgres:5432|' alembic.ini

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && cp alembic.ini /tmp/test-alembic.ini && sed -i 's|postgres:5432/insightflow|postgres-test:5432/insightflow_test|' /tmp/test-alembic.ini && alembic -c /tmp/test-alembic.ini upgrade head && exec uvicorn insightflow.app:create_app --factory --host 0.0.0.0 --port 8000"]
