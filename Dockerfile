FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY dellivery ./dellivery
RUN useradd --create-home app
USER app
CMD ["/app/.venv/bin/uvicorn", "dellivery.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
