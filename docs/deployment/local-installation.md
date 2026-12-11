# Local Installation Guide (Zero-Cost Local-First)

- **Document ID:** `MIP-DEP-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Prerequisites

- Git
- Docker & Docker Compose v2 (Docker Desktop on macOS/Windows, or Docker Engine on Linux)
- `>= 4 GB` available RAM (`8 GB` recommended when running local `sentence-transformers` embeddings)
- **No paid API keys, Etsy account, EverBee account, or MCP server required.**

---

## 2. Quickstart Steps (Target Experience for Phase 1–7)

1. **Clone Repository:**
   ```bash
   git clone https://github.com/maurcabezas/mip.git
   cd mip
   ```
2. **Create Local Configuration:**
   ```bash
   cp .env.example .env
   # Set a local POSTGRES_PASSWORD; leave optional API keys blank for $0 local mode
   # Note: Embeddings are optional (MIP_EMBEDDING_PROVIDER=none disables ML models).
   # Note: Gemini Developer API keys (Google AI Studio) are separate from consumer Gemini Advanced subscriptions.
   ```
3. **Start Core Services:**
   ```bash
   docker compose up -d
   ```
   Wait for `postgres`, `migrator`, `api`, `worker`, and `dashboard` to report `healthy`.
4. **Access MIP:**
   - **Dashboard:** `http://127.0.0.1:8501`
   - **REST API Docs (OpenAPI):** `http://127.0.0.1:8000/docs`

---

## 3. Native Development Mode (`./run_dev.sh`)

For active coding with FastAPI auto-reload, run:

```bash
cp .env.dev.example .env.dev
./run_dev.sh
```

This starts an isolated `mip-dev` PostgreSQL container on `127.0.0.1:5434` (`mip_dev`) and runs FastAPI (`:8005`), the worker, and Streamlit (`:8502`) natively via `uv`.
5. **Explore & Generate First Report:**
   - Browse pre-seeded sample topics, enable Wikimedia Pageviews or Public RSS feeds, or upload a Google Trends CSV export.
   - Generate a deterministic Trend & Opportunity Report with full score breakdowns and provenance.
