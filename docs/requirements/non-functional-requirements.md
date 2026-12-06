# Non-Functional Requirements Specification

- **Document ID:** `MIP-REQ-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Non-Functional Requirements Catalog

| ID | Category | Requirement & Measurable Target | Verification Method |
| :--- | :--- | :--- | :--- |
| **NFR-001** | **Performance** | REST API read endpoints for single-topic time series, scores, and clusters shall respond in `< 300 ms` at p95 under local/LAN single-team load (`<= 10` concurrent users). Semantic similarity top-20 queries over `<= 100k` embeddings via `pgvector` HNSW shall complete in `< 100 ms`. | Benchmark tests with seeded dataset (`pytest-benchmark` / API load test). |
| **NFR-002** | **Reliability** | Transient external provider errors (`429`, `503`, network timeouts) shall be isolated to the failing provider job via retries and circuit breakers; worker process crash rate from provider errors shall be `0%`. | Fault-injection integration tests with mocked HTTP failures. |
| **NFR-003** | **Availability** | Core API, dashboard, and PostgreSQL services shall support automatic container restart (`unless-stopped`) and expose `/health` and `/ready` probes for orchestration monitoring. | Docker Compose healthcheck verification. |
| **NFR-004** | **Security** | Secrets shall never be committed to Git, logged in stdout/files, or embedded in reports. LAN deployments shall enforce API token authentication or reverse-proxy auth, SSRF egress validation on user URLs, and parameterized SQL queries (zero string-interpolated SQL). PostgreSQL shall not be exposed on LAN interfaces by default. | `gitleaks` scan, Bandit/CodeQL SAST, SQL/SSRF security tests, Compose port audit. |
| **NFR-005** | **Maintainability** | Codebase shall enforce `ruff` linting/formatting, strict `mypy` type checking, modular package boundaries, and Architecture Decision Records (ADRs) for structural changes. | CI pipeline gates (`ruff`, `mypy`) and PR checklist. |
| **NFR-006** | **Portability** | Full core stack shall run identically on macOS (Apple Silicon/Intel), Linux x86_64/arm64, and LAN servers using Docker Compose without vendor-specific cloud services. | Multi-platform Docker build validation in CI + local/LAN smoke tests. |
| **NFR-007** | **Scalability** | Storage and indexing shall comfortably handle `>= 1,000,000` normalised time-series observations and `>= 100,000` topic/keyword embeddings on a single 8–16 GB RAM self-hosted node. | Synthetic volume benchmark in PostgreSQL + `pgvector`. |
| **NFR-008** | **Observability** | All services shall emit structured JSON logs with correlation IDs (`job_id`, `workflow_execution_id`, `provider_id`), track token/cost usage in `ai_executions`, and record `data_quality_records` and `audit_events`. | Log schema assertions and DB telemetry inspection. |
| **NFR-009** | **Testability** | Business logic, analytics, scoring, and LangGraph workflows shall be testable deterministically offline using mocked providers and mocked LLM clients. CI unit test coverage target: `>= 80%` on core domain packages. | `pytest --cov` in GitHub Actions without network access. |
| **NFR-010** | **Reproducibility** | Re-running deterministic trend classification or opportunity scoring against the same input observation snapshot and `formula_version` shall produce bit-for-bit identical numerical outputs. | Determinism regression tests in `pytest`. |
| **NFR-011** | **Data Quality** | Every ingested batch shall pass schema, UTC timestamp, scale-tag, and deduplication checks; quality failures shall be logged in `data_quality_records` and prevent silent corruption of analytical outputs. | Ingestion quality-gate unit and integration tests. |
| **NFR-012** | **Cost Efficiency** | Default local installation shall incur `$0` external API cost using local embeddings, sample datasets, and public APIs. Optional LLM workflows shall enforce configurable per-run and daily token/cost caps. | Zero-key startup smoke test + budget cap unit tests. |
| **NFR-013** | **Data Provenance** | 100% of normalised observations, semantic relationships, opportunity scores, and AI reports shall trace back to source provider ID, collection job ID, and timestamps. | Schema foreign-key constraints and provenance audit tests. |
| **NFR-014** | **Licensing Clarity** | MIP source code shall use Apache-2.0; any optional non-OSI components (e.g., n8n under Sustainable Use License) or LGPL dynamic dependencies (`psycopg` v3) shall be explicitly documented and isolated. | CI licence inventory check (`pip-licenses`) and [Security Architecture](../security/security-architecture.md) review. |
| **NFR-015** | **Graceful Degradation** | Disabling optional APIs, MCP servers, n8n, or LLM keys shall degrade only those specific enrichment features while keeping ingestion, analytics, scoring, API, and dashboard operational. | Feature-flag degradation integration tests. |
