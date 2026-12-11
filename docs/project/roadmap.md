# Implementation Roadmap

- **Document ID:** `MIP-PRJ-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

> Note: Complexity is estimated relatively (`Low`, `Medium`, `High`); calendar delivery dates are intentionally omitted per Phase 0 planning rules.
>
> **Lifecycle Update (Post-Phase 3):** Phase 3 consolidated Trend Analytics, Opportunity Scoring, and Core Semantic Clustering (`PR #14`). Phase 4 has been re-sequenced to deliver the **Streamlit + Plotly Dashboard MVP** incrementally (`4.1` First Visible Application → `4.2` Topic Explorer & Charts → `4.3` Opportunity Intelligence UI) ahead of LangGraph/GenAI workflows so product usability is validated early.

---

## Phase 0: Architecture & Technical Specification *(Current Phase)*
- **Objectives:** Establish complete system, data, analytics, semantic, AI, security, deployment, and LCM specifications prior to coding.
- **Deliverables:** `docs/` specification suite, C4/Mermaid diagrams, 11 ADRs, risk register, assumptions register, implementation backlog.
- **Exit Criteria:** Human review and approval of Phase 0 deliverables and resolution of blocking `OPEN-*` decisions.
- **Complexity:** Medium

---

## Phase 1: Engineering Foundation
- **Objectives:** Bootstrap Python project structure, Docker Compose core stack, CI/CD, PostgreSQL + `pgvector`, Alembic, FastAPI skeleton, and security baselines.
- **Features:** `pyproject.toml` (`ruff`, `mypy`, `pytest`), `Dockerfile`s, `docker-compose.yml` (`postgres`, `migrator`, `api`, `worker`), `/health` & `/ready`, structured JSON logging with secret redaction, GitHub Actions CI (`ruff`, `mypy`, `pytest`, `gitleaks`, `pip-audit`).
- **Dependencies:** Phase 0 approval.
- **Acceptance Criteria:** `docker compose up` boots healthy containers on `localhost` with `alembic upgrade head` passing and CI green.
- **Testing:** Unit tests for config/logging; integration test for DB connectivity & migrations.
- **Risks:** `pgvector` Docker image compatibility across arm64/x86_64.
- **Complexity:** Medium

---

## Phase 2: Data Ingestion Foundation
- **Objectives:** Implement `BaseProvider` contract, provider registry, rate limiter, circuit breaker, Bronze/Silver ingestion pipeline, UTC normalisation, quality gates, and sample dataset seeder.
- **Features:** `providers`, `provider_configs`, `background_jobs` (`FOR UPDATE SKIP LOCKED`), `collection_jobs`, `raw_observations`, `normalized_observations`, `keywords`, `topics`, `data_quality_records`, sample POD/e-commerce dataset seeder, Google Trends CSV importer.
- **Dependencies:** Phase 1.
- **Acceptance Criteria:** Sample dataset seeds cleanly; duplicate/revised observations handled idempotently; health status exposed via `/api/v1/providers`.
- **Testing:** Contract tests with mocked HTTP failures (`429`/`503`); deduplication & revision integration tests.
- **Risks:** Schema churn if `metric_scale` or revision keys are under-specified.
- **Complexity:** High

---

## Phase 3: Initial Public Data Providers
- **Objectives:** Deliver zero-cost core public providers (`core_public` tier).
- **Features:** Wikimedia Pageviews REST API v1 adapter (with compliant `User-Agent` and CC0 provenance), Public RSS/Atom feed adapter (with SSRF URL guard and `defusedxml`), optional Google Trends Alpha adapter stub/interface.
- **Dependencies:** Phase 2.
- **Acceptance Criteria:** Automated scheduled collection runs inside `mip-worker` for Wikimedia & RSS; SSRF tests block private IPs.
- **Testing:** Recorded HTTP fixture contract tests; SSRF security unit tests.
- **Risks:** Upstream RSS feed format variability; Wikimedia rate-limit throttling.
- **Complexity:** Medium

---

## Phase 4: Trend Analytics & Seasonal Intelligence
- **Objectives:** Implement deterministic trend classification, STL seasonal decomposition, anomaly/change-point detection, forecasting, and deterministic Opportunity Scoring.
- **Features:** `trend_classifications` across `30d`..`5y` windows, `opportunity_scores` with `UNKNOWN` competition handling, `GET /api/v1/topics/{id}/analytics` and `/score`.
- **Dependencies:** Phase 2–3.
- **Acceptance Criteria:** Bit-for-bit reproducible scores; `< 24m` series never classified as `Seasonal`; missing competition never treated as low competition.
- **Testing:** Golden synthetic time-series tests (Evergreen, Seasonal 2-cycle, Single-cycle spike, Emerging, Declining, Volatile).
- **Risks:** Edge-case numerical instabilities in STL on sparse series.
- **Complexity:** High

---

## Phase 5: Semantic Intelligence
- **Objectives:** Implement local offline embeddings, `pgvector` HNSW indexing, HDBSCAN/agglomerative clustering, entity extraction, and typed semantic relationships.
- **Features:** Optional local `sentence-transformers` (`intfloat/multilingual-e5-small` default, or `none` to disable), `embeddings`, `semantic_clusters`, `semantic_relationships` (`RELATED_TO`, `BELONGS_TO`, etc.), hybrid matching pipeline, `/api/v1/clusters`.
- **Dependencies:** Phase 2, Phase 4.
- **Acceptance Criteria:** Worked botanical wall-art example clusters related phrases offline at `$0` cost; top-20 similarity `< 100 ms`.
- **Testing:** Clustering coherence tests; `pgvector` HNSW integration benchmarks.
- **Risks:** Semantic false positives across homonyms; local CPU RAM usage on `8 GB` hosts.
- **Complexity:** High

---

## Phase 6: Generative AI & LangGraph
- **Objectives:** Implement `BaseLLMClient` (Gemini preferred, OpenAI optional), versioned prompt registry, 11-node LangGraph research workflow with PostgreSQL checkpointing, citation guards, and HITL review.
- **Features:** `ai_executions` cost tracking, `prompt_versions`, `research_reports` (Markdown & JSON), deterministic fallback when LLM disabled.
- **Dependencies:** Phase 4, Phase 5.
- **Acceptance Criteria:** Workflow pauses at Human Review and resumes cleanly across worker restarts; fabricated citations/numbers rejected; `$0` CI tests pass with mocked LLM.
- **Testing:** Adversarial prompt-injection tests, citation/numeric guard tests, Postgres checkpoint resume integration tests.
- **Risks:** LLM cost spikes, Gemini Free Tier privacy misconfiguration, schema validation failures.
- **Complexity:** High

---

## Phase 7: Dashboard & Automation
- **Objectives:** Build Streamlit Dashboard (`dashboard` container) consuming FastAPI `/api/v1`, plus LAN deployment hardening and Report export UI.
- **Features:** Topic explorer, trend/seasonality charts, opportunity breakdown viewer, CSV upload page, provider health monitor, HITL report approval queue, consistent LAN auth (`MIP_DEPLOYMENT_MODE` + `MIP_AUTH_MODE`) & reverse proxy docs.
- **Dependencies:** Phase 4–6.
- **Acceptance Criteria:** End-to-end Journey 1 (clone -> sample data -> report) and Journey 2 (LAN mode with auth) verified.
- **Testing:** API client contract tests; Compose E2E smoke test.
- **Risks:** Streamlit state/rerender UX friction on large tables.
- **Complexity:** Medium

---

## Phase 8: Optional Integrations
- **Objectives:** Deliver strictly optional, disabled-by-default integrations: Pinterest API v5, Etsy Open API v3, Reddit Data API, Amazon Creators API, EverBee Research MCP, and `--profile automation` n8n examples.
- **Features:** Feature-flagged optional providers, Streamable HTTP MCP client adapter, n8n sample webhook workflows.
- **Dependencies:** Phase 2, Phase 7.
- **Acceptance Criteria:** Disabling all Phase 8 integrations leaves Phases 1–7 100% functional; optional competition metrics populate `opportunity_scores.competition` only when available.
- **Testing:** Mocked OAuth/MCP contract tests; graceful degradation verification.
- **Risks:** Upstream API eligibility barriers (Amazon 10-sales rule, Reddit non-commercial limit, Pinterest video review).
- **Complexity:** High
