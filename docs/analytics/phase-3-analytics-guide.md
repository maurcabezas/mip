# Phase 3: Analytics, Clustering & Opportunity Intelligence Guide

- **Document ID:** `MIP-ANL-003`
- **Status:** Implemented (Phase 3)

---

## 1. Architecture Overview

Phase 3 adds deterministic market intelligence on top of Phase 2's normalised Silver observations without requiring any external LLM or paid API:

- **Pure Domain (`src/mip/analytics/`):**
  - `timeseries.py`: Homogeneous-series validation (`metric_scale` + `granularity` guard), coverage ratio, Theil-Sen slope, SMA/EMA, momentum, YoY delta, MAD outlier detection, and zero/near-zero baseline protection (`pct_change = None` when baseline `< 1e-3`).
  - `seasonality.py`: Monthly aggregation with strict `>= 24 months` (`>= 2` complete cycles) and `>= 80%` coverage guardrails. Single-cycle spikes are flagged `single_cycle_candidate=True` and never classified as `Seasonal`.
  - `classification.py`: Strict priority-ordered classification (`Unclassified`, `Seasonal`, `Event-driven`, `Emerging`, `Rising`, `Declining`, `Evergreen`, `Volatile`) with `HIGH` / `MEDIUM` / `LOW` / `INSUFFICIENT` confidence.
  - `scoring.py`: Explainable 0–100 `OpportunityScore` (`formula_version = "v1.0"`) with proportional weight re-normalisation, `UNKNOWN` (`null`) preservation for missing competition, `MEDIUM` confidence cap when competition is missing, and score withholding when minimum evidence is unmet.
  - `embeddings.py` & `clustering.py`: Deterministic average-linkage agglomerative clustering using cached `pgvector` cosine embeddings (`intfloat/multilingual-e5-small`, `384d` when enabled) or lexical token+trigram Jaccard similarity (`MIP_EMBEDDING_PROVIDER=none`, default).
- **Persistence (`src/mip/storage/models/analytics.py`, `src/mip/storage/analytics_repo.py`):**
  - Alembic migration `0003_analytics_and_intelligence` creates `topics`, `topic_keywords`, `embeddings` (with partial HNSW index for `384d`), `semantic_clusters`, `cluster_memberships`, `trend_classifications`, and `opportunity_scores`.
- **Worker & API (`src/mip/worker/main.py`, `src/mip/api/routes/analytics.py`):**
  - Asynchronous `run_analytics` and `run_clustering` jobs via PostgreSQL `background_jobs` (`FOR UPDATE SKIP LOCKED`).
  - ADR-013 authenticated endpoints under `/api/v1/analytics/*`.

---

## 2. API Endpoints

All endpoints require authentication when `MIP_AUTH_MODE` is `token` or `reverse_proxy`:

- `POST /api/v1/analytics/jobs` (`202 Accepted`) — enqueue `run_analytics` or `run_clustering`
- `GET /api/v1/analytics/jobs/{job_id}` — check job status
- `GET /api/v1/analytics/topics` — list active topics
- `GET /api/v1/analytics/topics/{topic_id}` — topic detail with trends & opportunity scores
- `GET /api/v1/analytics/trends` — filterable trend classifications
- `GET /api/v1/analytics/opportunities` — filterable opportunity scores & breakdowns
- `GET /api/v1/analytics/clusters` — current semantic clusters & members

---

## 3. Configuration Options

- `MIP_ANALYTICS_CONFIG_VERSION` (default `"v1.0"`)
- `MIP_EMBEDDINGS_ENABLED` (default `false`)
- `MIP_EMBEDDING_PROVIDER` (`"none"` | `"local"`, default `"none"`)
- `MIP_EMBEDDING_MODEL` (default `"intfloat/multilingual-e5-small"`)
- `MIP_CLUSTERING_SIMILARITY_THRESHOLD` (default `0.78`)
- `MIP_LEXICAL_SIMILARITY_THRESHOLD` (default `0.45`)

---

## 4. Known Limitations

- `competition`, `commercial`, and `suitability` dimensions default to `None` (`UNKNOWN`) until optional marketplace/taxonomy providers are enabled in later phases; scores with missing competition are capped at `MEDIUM` confidence.
- Local `sentence-transformers` model weights are not bundled in the base Docker image to keep the default footprint lightweight; lexical clustering runs out-of-the-box with `$0` RAM/API cost.
