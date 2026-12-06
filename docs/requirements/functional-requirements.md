# Functional Requirements Specification

- **Document ID:** `MIP-REQ-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Conventions

- **Priority (MoSCoW):** `Must` (core MVP), `Should` (high value), `Could` (optional/later phase).
- **Target Phase:** Mapped to [Implementation Roadmap](../project/roadmap.md) (Phases 1–8).

---

## 2. Functional Requirements Catalog

### FR-001: Provider Management
- **Priority:** `Must` | **Target Phase:** Phase 2
- **Description:** The platform shall provide a registry for discovering, enabling, disabling, configuring, and inspecting data providers conforming to the common provider contract.
- **Acceptance Criteria:**
  1. Providers can be listed via REST API and dashboard with their tier (`core_public`, `optional_api`, `optional_mcp`, `manual_import`), capabilities, and enabled status.
  2. Enabling or disabling a provider persists in configuration without requiring code changes or container rebuilds.
  3. Missing optional provider credentials do not prevent core application startup.

### FR-002: Automated Data Ingestion
- **Priority:** `Must` | **Target Phase:** Phase 2–3
- **Description:** The platform shall execute asynchronous collection jobs against enabled providers, storing immutable raw payloads alongside job metadata.
- **Acceptance Criteria:**
  1. Every collection run creates a `collection_jobs` record with status (`pending`, `running`, `succeeded`, `partial`, `failed`), start/end timestamps, and item counts.
  2. Raw provider responses are persisted unmodified in `raw_observations` before normalisation.
  3. Transient HTTP failures (`429`, `503`, timeouts) trigger bounded exponential backoff retries honoring `Retry-After` headers.

### FR-003: Data Normalisation
- **Priority:** `Must` | **Target Phase:** Phase 2–3
- **Description:** The platform shall transform provider-specific raw payloads into canonical time-series, keyword, and entity records in UTC.
- **Acceptance Criteria:**
  1. All timestamps are stored as timezone-aware UTC (`TIMESTAMPTZ`), preserving both `observed_at` and `collected_at`.
  2. Duplicate observations for the same `(provider_id, topic/keyword, market, granularity, observed_at)` are deduplicated or recorded as explicit revisions without silent data loss.
  3. Relative indices (e.g., 0–100 search interest) are tagged with `metric_scale = 'relative_index'` and never stored as absolute search volume.

### FR-004: Historical Data Storage
- **Priority:** `Must` | **Target Phase:** Phase 2
- **Description:** The platform shall retain multi-year longitudinal observation histories and support historical backfills and upstream corrections.
- **Acceptance Criteria:**
  1. Queries can retrieve time-series slices across 30d, 90d, 6m, 12m, 24m, and 5y windows in under 500 ms for a single topic.
  2. Upstream revisions to historical data points create a new revision sequence while retaining auditability of prior values.
  3. Bundled sample datasets can be seeded cleanly into historical tables for immediate offline evaluation.

### FR-005: Keyword Discovery
- **Priority:** `Must` | **Target Phase:** Phase 3–5
- **Description:** The platform shall extract, normalise, and track candidate keywords from public feeds, Wikimedia page titles, manual CSVs, and optional APIs.
- **Acceptance Criteria:**
  1. Keywords are canonicalised (lowercased, whitespace-normalised, language-tagged) while preserving original surface forms.
  2. Each keyword links to at least one source observation or manual seed provenance record.

### FR-006: Topic Discovery
- **Priority:** `Must` | **Target Phase:** Phase 3–5
- **Description:** The platform shall group related keyword variants into canonical market topics across domains and geographic markets.
- **Acceptance Criteria:**
  1. Users can create topics manually or promote discovered keyword groups into tracked topics.
  2. Topics support domain/category tags and geographic market associations without hardcoding POD-only schemas.

### FR-007: Semantic Clustering
- **Priority:** `Must` | **Target Phase:** Phase 5
- **Description:** When embeddings are enabled, the platform shall compute vector embeddings for topics and keywords, store them in `pgvector`, and cluster semantically related phrases across data sources; when disabled, it shall degrade cleanly to deterministic lexical matching.
- **Acceptance Criteria:**
  1. Embeddings are strictly optional (`MIP_EMBEDDING_PROVIDER=none` disables ML models); when enabled locally, default multilingual embedding generation (`intfloat/multilingual-e5-small`) operates offline with zero paid API calls.
  2. Related phrases (e.g., *"vintage botanical posters"*, *"botanical kitchen wall art"*, *"herbarium illustrations"*) are grouped into a common semantic cluster with measurable cosine similarity.
  3. Semantic relationships (`RELATED_TO`, `BELONGS_TO`, `POPULAR_IN`, `TRENDING_DURING`, `SUITABLE_FOR`, `DERIVED_FROM`) store explicit confidence scores and evidence references.

### FR-008: Trend Classification
- **Priority:** `Must` | **Target Phase:** Phase 4
- **Description:** The platform shall deterministically classify each topic's trend trajectory into `Evergreen`, `Seasonal`, `Emerging`, `Declining`, `Volatile`, `Event-driven`, or `Unclassified`.
- **Acceptance Criteria:**
  1. Classifications are computed purely in deterministic Python with versioned rule parameters (`analytics_version`).
  2. Topics failing minimum observation coverage thresholds are classified as `Unclassified` with `INSUFFICIENT` confidence rather than guessed.
  3. Every classification record stores supporting metrics (slope, YoY delta, CV, seasonal strength) and confidence level.

### FR-009: Seasonal Analysis
- **Priority:** `Must` | **Target Phase:** Phase 4
- **Description:** The platform shall decompose multi-year time series to identify recurring annual seasonality, peak months/weeks, and lead-in windows.
- **Acceptance Criteria:**
  1. Seasonal strength and peak periods are computed via deterministic decomposition (e.g., STL).
  2. A topic **shall never** be classified as reliably `Seasonal` based on a single annual cycle (`< 24 months` of data); single-cycle peaks are flagged as `LOW` confidence or `Event-driven` pending a second cycle.

### FR-010: Evergreen Detection
- **Priority:** `Must` | **Target Phase:** Phase 4
- **Description:** The platform shall identify topics with sustained baseline demand and low seasonal/erratic volatility across >=12 months.
- **Acceptance Criteria:**
  1. Evergreen candidates demonstrate non-zero median demand, bounded coefficient of variation, and absence of strong seasonal spikes or sustained negative slope.

### FR-011: Emerging Trend Detection
- **Priority:** `Must` | **Target Phase:** Phase 4
- **Description:** The platform shall detect accelerating upward momentum and recent change-points across 30d, 90d, and 6m windows.
- **Acceptance Criteria:**
  1. Momentum, recent-vs-baseline growth rate, and change-point signals are calculated deterministically.
  2. Short-term spikes are distinguished from sustained multi-week acceleration.

### FR-012: Opportunity Scoring
- **Priority:** `Must` | **Target Phase:** Phase 4
- **Description:** The platform shall compute a transparent, deterministic opportunity score (0–100) across configurable weighted dimensions.
- **Acceptance Criteria:**
  1. Scores are computed strictly by deterministic formulas, never generated by an LLM.
  2. When competition data is unavailable, competition remains `UNKNOWN` (`null`) and is **never** silently treated as low competition.
  3. Every score exposes a full dimension-by-dimension breakdown, weights used, missing dimensions, and confidence level.

### FR-013: AI-Assisted Research
- **Priority:** `Should` | **Target Phase:** Phase 6
- **Description:** The platform shall execute stateful LangGraph research workflows that synthesise deterministic analytics, semantic clusters, and evidence into grounded explanations and niche hypotheses.
- **Acceptance Criteria:**
  1. Workflow state checkpoints persist in PostgreSQL and support pause/resume for human review.
  2. LLM outputs conform to strict Pydantic v2 schemas and pass citation/numeric verification against stored database values.
  3. External text inputs are isolated as untrusted data to mitigate prompt injection.

### FR-014: Report Generation
- **Priority:** `Must` | **Target Phase:** Phase 6–7
- **Description:** The platform shall generate structured market intelligence reports (JSON and Markdown) clearly separating historical facts, statistical calculations, forecasts, and AI interpretations.
- **Acceptance Criteria:**
  1. Reports include provenance metadata, formula versions, model/prompt versions (when AI is used), and confidence badges.
  2. Reports can be generated deterministically even when no LLM provider is configured (AI narrative section omitted with clear notice).

### FR-015: Dashboard
- **Priority:** `Must` | **Target Phase:** Phase 7
- **Description:** The platform shall provide a Streamlit web dashboard for exploring topics, trends, semantic clusters, opportunity scores, provider health, and research reports.
- **Acceptance Criteria:**
  1. Users can filter topics by trend class, market, confidence, and opportunity score.
  2. Users can trigger manual CSV imports, collection jobs, and research workflows from the UI.
  3. Users can inspect score breakdowns and approve/reject pending AI research reports.

### FR-016: REST API
- **Priority:** `Must` | **Target Phase:** Phase 1–7
- **Description:** The platform shall expose a versioned OpenAPI-documented REST API (`/api/v1/...`) via FastAPI for internal UI consumption and external consumers (such as Podlisto).
- **Acceptance Criteria:**
  1. Interactive OpenAPI (`/docs`) and health (`/health`, `/ready`) endpoints are available.
  2. External consumers can query topics, trends, opportunity scores, semantic clusters, and reports without accessing the database directly.

### FR-017: Scheduled Collection
- **Priority:** `Must` | **Target Phase:** Phase 2–7
- **Description:** The platform shall support recurring scheduled data collection and analytics refreshes via its built-in worker scheduler, with optional n8n webhook/workflow triggers.
- **Acceptance Criteria:**
  1. Core scheduled jobs run inside the Python worker without requiring n8n.
  2. Schedules are configurable per provider and respect rate-limit budgets.

### FR-018: Provider Health Monitoring
- **Priority:** `Must` | **Target Phase:** Phase 2
- **Description:** The platform shall continuously track provider availability, error rates, latency, and quota consumption.
- **Acceptance Criteria:**
  1. Health status (`healthy`, `degraded`, `unhealthy`, `unconfigured`) is exposed via API and dashboard.
  2. Repeated consecutive failures trip a circuit breaker and surface actionable diagnostics without crashing the worker.

### FR-019: Optional Integrations
- **Priority:** `Could` | **Target Phase:** Phase 8
- **Description:** The platform shall support optional APIs (Etsy v3, Pinterest v5, Reddit, Amazon Creators API), optional MCP servers (e.g., EverBee Research MCP), and optional n8n automation.
- **Acceptance Criteria:**
  1. All optional integrations are disabled by default and isolated behind feature flags/profiles.
  2. Enabling or disabling an optional integration never alters core schema integrity or breaks core providers.

### FR-020: Manual Data Import & Sample Datasets
- **Priority:** `Must` | **Target Phase:** Phase 2–3
- **Description:** The platform shall support importing CSV/JSON datasets (including Google Trends web UI CSV exports) and seeding curated sample datasets.
- **Acceptance Criteria:**
  1. A user with zero external API keys can seed the sample dataset on first boot and run end-to-end analytics.
  2. Uploaded Google Trends CSVs are validated, parsed in UTC, tagged as `relative_index`, and traceable to the uploaded file hash.
