# Docker Compose Architecture

- **Document ID:** `MIP-DEP-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Service Topology & Responsibilities

| Service | Image / Base | Networks | Health Check | `depends_on` Condition | Restart Policy |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `postgres` | `pgvector/pgvector:pg16` | `mip_internal` | `pg_isready -U ${POSTGRES_USER}` | None | `unless-stopped` |
| `migrator` | MIP image (one-shot) | `mip_internal` | Exits `0` after `alembic upgrade head` | `postgres` (`service_healthy`) | `no` |
| `api` | MIP image (`python:3.12-slim`) | `mip_edge`, `mip_internal` | `GET http://127.0.0.1:8000/health` | `migrator` (`service_completed_successfully`) | `unless-stopped` |
| `worker` | MIP image (`python:3.12-slim`) | `mip_internal`, `mip_egress` | Worker heartbeat / DB ping | `migrator` (`service_completed_successfully`) | `unless-stopped` |
| `dashboard` | MIP image (`python:3.12-slim`) | `mip_edge` | `GET http://127.0.0.1:8501/_stcore/health` | `api` (`service_healthy`) | `unless-stopped` |
| `n8n` *(Optional)* | `n8nio/n8n` (`--profile automation`) | `mip_edge` | `GET http://127.0.0.1:5678/healthz` | `api` (`service_healthy`) | `unless-stopped` |

**Note on n8n Licensing:** `n8n` is licensed under the **Sustainable Use License (SUL)**, not Apache-2.0. It is strictly isolated under `--profile automation` and is never required by core MIP services.

---

## 2. Networks & Persistent Volumes

- **`mip_internal` (`internal: true`):** Isolates `postgres` with zero internet egress and zero host port bindings.
- **`mip_egress`:** Standard outbound bridge network attached to `worker` so background ingestion/LLM jobs can reach external HTTPS APIs while exposing zero inbound host ports.
- **`mip_edge`:** Exposes `api` (`${MIP_BIND_HOST:-127.0.0.1}:8000:8000`) and `dashboard` (`${MIP_BIND_HOST:-127.0.0.1}:8501:8501`).
- **Named Volumes:**
  - `pg_data` -> `/var/lib/postgresql/data`
  - `mip_reports` -> `/app/data/reports`
  - `mip_models` -> `/app/data/models` (caches local `sentence-transformers` weights offline)
  - `n8n_data` -> `/home/node/.n8n` (only when `--profile automation` is active)

---

## 3. Environment Variables (Parameterized, Zero Hardcoded IPs)

| Variable | Default (`localhost`) | Description |
| :--- | :--- | :--- |
| `MIP_ENV` | `development` | Runtime environment (`development`, `production`) |
| `MIP_DEPLOYMENT_MODE` | `localhost` | `localhost` or `lan` (enforces fail-fast auth guard on `lan`) |
| `MIP_AUTH_MODE` | `none` | `none` (localhost only), `token` (API Bearer + Dashboard login), or `reverse_proxy` |
| `MIP_BIND_HOST` | `127.0.0.1` | Host interface to bind `api` and `dashboard` (`0.0.0.0` or LAN IP for direct LAN, or `127.0.0.1` behind reverse proxy) |
| `MIP_PUBLIC_URL` | `http://localhost:8501` | External URL used for CORS, LAN detection, and report links |
| `MIP_API_AUTH_TOKEN` | *(empty on localhost)* | Mandatory Bearer token whenever `MIP_AUTH_MODE != none` |
| `POSTGRES_DB` / `USER` / `PASSWORD` | `mip` / `mip` / *(required)* | PostgreSQL credentials |
| `MIP_SEED_SAMPLE_DATA` | `true` | Automatically seeds bundled POD/e-commerce sample dataset on empty DB |
| `MIP_EMBEDDINGS_ENABLED` | `true` | Enables or disables vector embeddings (`false` degrades cleanly to lexical mode) |
| `MIP_EMBEDDING_PROVIDER` | `local` | `local` (`sentence-transformers`), `none`, `gemini`, or `openai` |
| `MIP_EMBEDDING_MODEL` | `intfloat/multilingual-e5-small` | Active local embedding model (384d; alternatives: `BAAI/bge-small-en-v1.5`, `all-MiniLM-L6-v2`) |
| `GEMINI_API_KEY` | *(optional)* | Enables optional Gemini Developer API synthesis (separate from consumer Gemini Advanced subscription) |
| `OPENAI_API_KEY` | *(optional)* | Optional alternative LLM/embedding key |

---

## 4. Backup & Recovery

- **Logical Backup:** Scheduled `pg_dump -Fc -U ${POSTGRES_USER} ${POSTGRES_DB}` executed from a host cron/systemd timer via `docker compose exec -T postgres` to an encrypted backup directory.
- **Restore Verification:** Periodically test `pg_restore` into an ephemeral `pgvector:pg16` container and verify row counts on `normalized_observations` and `research_reports`.
