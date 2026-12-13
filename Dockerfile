# syntax=docker/dockerfile:1

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.5.14 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra genai --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --extra genai --no-editable


FROM python:3.12-slim AS runtime

RUN groupadd --gid 1000 mip \
    && useradd --uid 1000 --gid mip --create-home --shell /usr/sbin/nologin mip

WORKDIR /app
COPY --from=builder --chown=mip:mip /app/.venv /app/.venv
COPY --chown=mip:mip alembic.ini /app/alembic.ini
COPY --chown=mip:mip migrations /app/migrations

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER mip
EXPOSE 8000

CMD ["uvicorn", "mip.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
