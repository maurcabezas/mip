# Data Architecture

- **Document ID:** `MIP-DATA-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Storage Engine Evaluation: PostgreSQL 16 + pgvector

MIP selects **PostgreSQL 16 with `pgvector`** as its unified analytical, relational, vector, and checkpoint store (see [ADR-002](../decisions/ADR-002-postgresql-and-pgvector.md)).

- **Why PostgreSQL + pgvector:**
  - Supports ACID transactions, composite time-series indexing, JSONB semi-structured payloads, full-text search (`tsvector`), and HNSW approximate nearest-neighbor vector search in a single container.
  - Eliminates the operational overhead of running separate OLTP, vector (Qdrant/Milvus), and graph (Neo4j) databases on a local-first node.
  - Native compatibility with `langgraph-checkpoint-postgres` for durable AI workflow state.
- **Why NOT a Graph Database:**
  - MIP's semantic relationships (`RELATED_TO`, `BELONGS_TO`, `POPULAR_IN`, `TRENDING_DURING`, `SUITABLE_FOR`, `DERIVED_FROM`) are 1–2 hop typed edges with confidence scores and provenance pointers. Recursive CTEs and indexed adjacency tables in PostgreSQL handle this cleanly without a dedicated graph engine (see [ADR-008](../decisions/ADR-008-semantic-relationship-storage.md)).

---

## 2. Three-Tier Logical Data Model (Medallion Pattern)

| Tier | Purpose | Mutability | Key Tables |
| :--- | :--- | :--- | :--- |
| **Raw / Bronze** | Immutable verbatim payloads from providers/CSV uploads with HTTP/job metadata. | Append-only (immutable) | `collection_jobs`, `raw_observations` |
| **Normalised / Silver** | Canonical UTC time-series, deduplicated observations, keywords, topics, entities, markets. | Versioned (`revision_seq`, `is_current`) | `normalized_observations`, `keywords`, `topics`, `entities`, `geographic_markets`, `product_categories`, `seasonal_events` |
| **Derived / Gold** | Embeddings, semantic clusters, typed relationships, deterministic trend/seasonal/opportunity outputs, reports, AI telemetry. | Recomputable & version-stamped | `embeddings`, `semantic_clusters`, `semantic_relationships`, `trend_classifications`, `opportunity_scores`, `research_reports`, `ai_executions` |

---

## 3. Temporal Semantics, Revisions & Deduplication

### 3.1 Dual Timestamps & UTC Enforcement
- **Every timestamp column** uses PostgreSQL `TIMESTAMPTZ` stored in **UTC**.
- Every observation records two distinct timestamps:
  - `observed_at`: When the market signal occurred in the real world (e.g., Wikimedia pageview date, Google Trends week start).
  - `collected_at`: When MIP fetched or imported the record.

### 3.2 Deduplication & Historical Corrections
- Upstream providers (notably Google Trends and Wikimedia) occasionally revise recent historical data points.
- `normalized_observations` enforces a natural uniqueness key on `(provider_id, keyword_id, market_id, metric_name, granularity, observed_at, revision_seq)`.
- **Identical re-ingestion:** Detected via `payload_hash` / value equality and skipped idempotently.
- **Upstream correction:** When a newer `collection_job` observes a changed value for an existing `(provider_id, keyword_id, market_id, metric_name, granularity, observed_at)`, the prior row is marked `is_current = FALSE` and a new row is inserted with `revision_seq = prev + 1`, `is_current = TRUE`, and `supersedes_id = prev.id`.
- Analytical queries filter `WHERE is_current = TRUE` by default while preserving full historical auditability.

### 3.3 Scale & Unit Discipline
- `metric_scale` explicitly distinguishes `relative_index` (0–100 per-query score), `absolute_count` (e.g., Wikimedia pageviews), `growth_pct`, and `currency_amount`. Cross-provider aggregation never averages incompatible scales directly without documented normalisation.
