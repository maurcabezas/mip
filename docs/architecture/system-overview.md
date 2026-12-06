# System Architecture Overview

- **Document ID:** `MIP-ARCH-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Architectural Style: Modular Monolith

MIP adopts a **Modular Monolith** architecture deployed via Docker Compose (see [ADR-001](../decisions/ADR-001-modular-monolith-architecture.md)).

**Why not microservices initially?**
- MIP is a local-first, single-node/self-hosted platform targeting `<= 10` concurrent users.
- Microservices would introduce distributed transactions, network serialization overhead, service discovery, and multi-repo/multi-container operational burden without scaling justification.
- Instead, MIP enforces **strict internal Python package boundaries** (domain modules communicating via typed service interfaces and PostgreSQL) while separating runtime processes cleanly into three stateless Python containers (`api`, `worker`, `dashboard`) backed by a single `postgres` (`pgvector`) instance.

---

## 2. Technology Stack Evaluation & Boundaries

| Component | Role & Responsibility | Explicit Boundary | ADR |
| :--- | :--- | :--- | :--- |
| **FastAPI Backend** | Versioned REST API (`/api/v1`), OpenAPI docs, consistent LAN Bearer auth enforcement ([ADR-013](../decisions/ADR-013-lan-authentication-model.md)), request validation (Pydantic v2), job dispatch, and read/query endpoints for Dashboard and external consumers (e.g., Podlisto). | Never executes long-running ingestion, heavy clustering, or LLM graphs inline in HTTP request handlers; delegates to the Worker via PostgreSQL. | [ADR-003](../decisions/ADR-003-fastapi-backend.md) |
| **PostgreSQL 16** | System of record for raw payloads, normalised time-series, topics, semantic relationships, analytics results, opportunity scores, LangGraph checkpoints, audit logs, and `FOR UPDATE SKIP LOCKED` job queue ([ADR-012](../decisions/ADR-012-postgresql-job-queue.md)). | Only accessed by `api` and `worker` (and `pg_dump` backups); never exposed directly to the LAN or queried directly by `dashboard` or external consumers. | [ADR-002](../decisions/ADR-002-postgresql-and-pgvector.md) |
| **pgvector** | Vector similarity indexing (HNSW, cosine distance) and storage inside PostgreSQL for optional topic/keyword/entity embeddings. | Eliminates need for a separate vector DB or graph DB in Phase 0–8. | [ADR-002](../decisions/ADR-002-postgresql-and-pgvector.md) |
| **Python Worker** | Asynchronous background execution via PostgreSQL `FOR UPDATE SKIP LOCKED` queue: scheduled & on-demand provider ingestion, normalisation, deterministic trend/seasonal analytics, opportunity scoring, optional local multilingual embeddings/clustering, and embedded LangGraph research workflows. | Owns all external HTTP/API/MCP egress (via `mip_egress`, subject to SSRF guards) and all CPU/IO-intensive processing; zero inbound host ports. | [ADR-001](../decisions/ADR-001-modular-monolith-architecture.md) |
| **Streamlit Dashboard** | Interactive local/LAN web UI for topic exploration, trend charts, score breakdowns, CSV uploads, provider health, and human-in-the-loop report review, with session/reverse-proxy auth on LAN. | Communicates **exclusively** with the FastAPI REST API over HTTP; zero direct SQL or provider imports. | [ADR-004](../decisions/ADR-004-streamlit-dashboard.md) |
| **LangGraph** | Stateful, checkpointed AI research graph (`langgraph` + `langgraph-checkpoint-postgres`, both MIT-licensed) running **embedded inside the Python Worker**. | Handles only narrative synthesis, structured explanation, and human-review orchestration; never computes scores or trend classifications. | [ADR-005](../decisions/ADR-005-langgraph-research-workflows.md) |
| **n8n (Optional)** | External workflow automation (e.g., weekly Slack/email digests, custom webhook triggers) running under an isolated Docker Compose profile (`--profile automation`). | Strictly optional and separately licensed (Sustainable Use License); communicates solely via MIP's REST API. | [ADR-006](../decisions/ADR-006-optional-n8n-integration.md) |
| **Docker Compose** | Portable multi-container orchestration across macOS, Linux, and LAN servers with isolated networks (`mip_edge`, `mip_internal`), volumes, and health checks. | Single-node deployment unit; Kubernetes is out of scope for Phase 0–8. | [ADR-009](../decisions/ADR-009-docker-compose-deployment.md) |

---

## 3. Architecture Diagrams Index

1. [C4 System Context Diagram](./c4-context.md) — Actors, external data sources, AI providers, and downstream consumers.
2. [C4 Container Diagram](./c4-containers.md) — Runtime containers, protocols, and data ownership.
3. [Component Architecture Diagram](./component-architecture.md) — Internal Python package structure and dependency rules.
4. [Data Flow & Research Workflow Diagrams](./data-flow.md) — End-to-end data pipeline and 11-node LangGraph research flow.
5. [Deployment Architecture Diagram](./deployment-architecture.md) — Localhost vs configurable LAN topology, network isolation, and volumes.
