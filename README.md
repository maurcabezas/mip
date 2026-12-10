# MIP — Market Intelligence Platform

Open-source, local-first market intelligence platform for automated trend discovery, semantic analysis, and evidence-backed market research.

Licensed under the [Apache License 2.0](LICENSE). See [docs/README.md](docs/README.md) for the complete architecture specification and [SECURITY.md](SECURITY.md) for security guidelines.

---

## Current Status: Phase 1 — Engineering Foundation

Phase 1 establishes the core Python 3.12 packaging, ADR-013 fail-fast configuration, redacted structured logging, async SQLAlchemy + `pgvector` Alembic migrations, FastAPI health/readiness/auth endpoints, minimal worker heartbeat, Docker Compose stack, and GitHub Actions CI.

---

## Local Quickstart (Docker Compose)

1. Copy the environment template and set a non-default `POSTGRES_PASSWORD` for persistent deployments:
   ```bash
   cp .env.example .env
   ```
2. Generate the lockfile (if not yet present) and start the core stack:
   ```bash
   uv lock
   docker compose up -d --build
   ```
3. Verify health and readiness:
   ```bash
   curl http://127.0.0.1:8000/health
   curl http://127.0.0.1:8000/ready
   ```

---

## Local Development & Testing

```bash
# Install exact locked dependencies
uv sync --frozen

# Lint, format check, and strict type check
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests

# Offline unit tests (>= 80% coverage)
uv run pytest tests/unit --cov=mip --cov-fail-under=80

# PostgreSQL + pgvector integration tests (uses test-only loopback 127.0.0.1:5433)
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d postgres
set -a && source .env && set +a
TEST_DATABASE_ADMIN_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:5433/postgres" \
  uv run pytest tests/integration -m integration
docker compose up -d   # Return to normal unpublished PostgreSQL networking
```

### Updating Dependencies (`uv.lock`)

1. Edit `pyproject.toml`
2. Run `uv lock --upgrade-package <package-name>`
3. Run `uv run pip-audit`, `ruff`, `mypy`, and `pytest` before committing `pyproject.toml` and `uv.lock` together.
