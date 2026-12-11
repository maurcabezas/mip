# MIP — Market Intelligence Platform

Open-source, local-first market intelligence platform for automated trend discovery, semantic analysis, and evidence-backed market research.

Licensed under the [Apache License 2.0](LICENSE). See [docs/README.md](docs/README.md) for the complete architecture specification and [SECURITY.md](SECURITY.md) for security guidelines.

---

## Current Status: Phase 4.1 — First Visible Application

Phase 4.1 adds the HTTP-decoupled Streamlit operations dashboard (`:8501`, `Dockerfile.dashboard`) on top of MIP's Phase 1–3 ingestion, PostgreSQL `FOR UPDATE SKIP LOCKED` job queue, deterministic trend analytics, semantic clustering, and opportunity scoring backend.

---

## Development Workflow (`./run_dev.sh`)

Run FastAPI (`--reload` on `:8005`), Streamlit (`:8502`), and the worker natively via `uv` against an isolated `mip-dev` PostgreSQL container (`127.0.0.1:5434`, volume `pg_dev_data`):

```bash
cp .env.dev.example .env.dev
./run_dev.sh
```

`run_dev.sh` sets `MIP_ENV_FILE=.env.dev` so development processes never inherit production `.env` settings, and uses `setsid` process groups for clean `Ctrl+C` shutdown.

---

## Production Deployment (`./deploy.sh`)

1. Copy the environment template and configure production settings & strong secrets:
   ```bash
   cp .env.example .env
   ```
2. Run the manual deployment script (validates `.env` and Compose config, builds images, preserves `mip_pg_data`, prints the `pg_dump -Fc` backup command, requires explicit `'yes'` confirmation before running migrations, and selectively updates `api`, `worker`, and `dashboard`):
   ```bash
   ./deploy.sh
   ```

---

## Local Development & Testing

```bash
# Install exact locked dependencies (add --extra dashboard when running Streamlit locally)
uv sync --frozen --extra dev --extra dashboard

# Lint, format check, and strict type check
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests

# Offline unit tests (>= 80% coverage)
uv run pytest tests/unit --cov=mip --cov-fail-under=80

# Isolated PostgreSQL + pgvector integration tests (standalone mip-test on 127.0.0.1:5435, tmpfs)
docker compose -p mip-test -f docker-compose.test.yml up -d --wait
TEST_DATABASE_ADMIN_URL=postgresql://mip_test:mip-local-test-only@127.0.0.1:5435/mip_test \
  uv run pytest tests/integration -m integration -v
docker compose -p mip-test -f docker-compose.test.yml down
```

### Updating Dependencies (`uv.lock`)

1. Edit `pyproject.toml`
2. Run `uv lock --upgrade-package <package-name>`
3. Run `uv run pip-audit`, `ruff`, `mypy`, and `pytest` before committing `pyproject.toml` and `uv.lock` together.
