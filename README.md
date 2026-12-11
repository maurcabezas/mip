# MIP — Market Intelligence Platform

Open-source, local-first market intelligence platform for automated trend discovery, semantic analysis, and evidence-backed market research.

Licensed under the [Apache License 2.0](LICENSE). See [docs/README.md](docs/README.md) for the complete architecture specification and [SECURITY.md](SECURITY.md) for security guidelines.

---

## Current Status: Phase 4.1 — First Visible Application

Phase 4.1 adds the HTTP-decoupled Streamlit operations dashboard (`:8501`, `Dockerfile.dashboard`) on top of MIP's Phase 1–3 ingestion, PostgreSQL `FOR UPDATE SKIP LOCKED` job queue, deterministic trend analytics, semantic clustering, and opportunity scoring backend.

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
3. Verify health, readiness, and the Streamlit dashboard:
   ```bash
   curl http://127.0.0.1:8000/health
   curl http://127.0.0.1:8000/ready
   # Open http://127.0.0.1:8501 in your browser (or your configured MIP_BIND_HOST:8501 on LAN)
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

# PostgreSQL + pgvector integration tests (uses test-only loopback 127.0.0.1:5433)
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d postgres
TEST_DATABASE_ADMIN_URL=$(python3 -c '
from urllib.parse import quote_plus
env = {}
for line in open(".env"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip("\x27\"")
u, p = quote_plus(env["POSTGRES_USER"]), quote_plus(env["POSTGRES_PASSWORD"])
print(f"postgresql://{u}:{p}@127.0.0.1:5433/postgres")
') uv run pytest tests/integration -m integration -v

# Restore normal unpublished PostgreSQL networking & verify port 5432 is not published
docker compose up -d --force-recreate postgres
docker inspect "$(docker compose ps -q postgres)" \
  --format '{{json .NetworkSettings.Ports}}'
docker network ls \
  --filter label=com.docker.compose.network=mip_test_loopback \
  -q | xargs -r docker network rm
```

### Updating Dependencies (`uv.lock`)

1. Edit `pyproject.toml`
2. Run `uv lock --upgrade-package <package-name>`
3. Run `uv run pip-audit`, `ruff`, `mypy`, and `pytest` before committing `pyproject.toml` and `uv.lock` together.
