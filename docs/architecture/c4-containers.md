# C4 Level 2 — Container Diagram

- **Document ID:** `MIP-ARCH-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Container Diagram

```mermaid
flowchart TB
    browser["User Browser (Localhost or LAN)"]
    ext_client["External API Consumer (e.g., Podlisto)"]

    subgraph mip_boundary["MIP Docker Compose Stack"]
        dashboard["Streamlit Dashboard (Python UI, Port 8501)"]
        api["FastAPI Backend (REST API v1, Port 8000)"]
        worker["Python Worker (Ingestion, Analytics, Semantic, Embedded LangGraph)"]
        db[("PostgreSQL 16 + pgvector (Port 5432, Internal Only)")]
        n8n["Optional n8n Container (Automation Profile, Port 5678)"]
    end

    ext_sources["External Data & AI Providers (HTTPS / MCP)"]

    browser -->|"HTTP / WebSocket"| dashboard
    ext_client -->|"HTTPS / JSON (REST API v1)"| api
    dashboard -->|"HTTP / JSON (REST API v1)"| api

    api -->|"asyncpg (SQL + pgvector)"| db
    worker -->|"asyncpg / psycopg (SQL + pgvector + LangGraph Checkpoints)"| db
    worker -->|"Outbound HTTPS (Rate-Limited, SSRF-Guarded)"| ext_sources

    n8n -.->|"Optional REST API v1 Calls"| api
```

---

## 2. Container Responsibilities & Boundaries

1. **Streamlit Dashboard (`dashboard`):**
   - Renders interactive charts, trend classifications, opportunity score breakdowns, provider health status, and report review queues. Enforces session token login or reverse-proxy auth when deployed on LAN.
   - **Boundary:** Never connects directly to PostgreSQL; all reads and mutations flow through `api` over `/api/v1`.
2. **FastAPI Backend (`api`):**
   - Exposes versioned REST endpoints (`/api/v1`), OpenAPI documentation (`/docs`), and health probes (`/health`, `/ready`).
   - Enforces consistent Bearer token authentication on LAN deployments and enqueues asynchronous collection/research jobs into PostgreSQL (`background_jobs`).
3. **Python Worker (`worker`):**
   - Claims jobs from PostgreSQL using `FOR UPDATE SKIP LOCKED` ([ADR-012](../decisions/ADR-012-postgresql-job-queue.md)) and runs scheduled tasks (internal async cron loop).
   - Executes provider ingestion, normalisation, deterministic trend/seasonal analytics, deterministic opportunity scoring, optional local embedding/clustering, and embedded LangGraph workflows.
4. **PostgreSQL 16 + pgvector (`postgres`):**
   - Single persistent data store on `mip_internal` network (never bound to host LAN interfaces by default).
   - Stores Bronze/Silver/Gold data tiers, `pgvector` HNSW indexes, job state, and LangGraph checkpoints.
5. **Optional n8n (`n8n`):**
   - Activated only via `docker compose --profile automation up`. Isolated for licensing clarity ([ADR-006](../decisions/ADR-006-optional-n8n-integration.md)).
