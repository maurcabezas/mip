# Logical Database Schema

- **Document ID:** `MIP-DATA-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    providers ||--o{ provider_configs : "has"
    providers ||--o{ collection_jobs : "executes"
    collection_jobs ||--o{ raw_observations : "captures"
    raw_observations ||--o{ normalized_observations : "normalises_to"
    providers ||--o{ normalized_observations : "sources"
    geographic_markets ||--o{ normalized_observations : "scopes"
    keywords ||--o{ normalized_observations : "measures"

    topics ||--o{ topic_keywords : "groups"
    keywords ||--o{ topic_keywords : "belongs_to"
    topics ||--o{ trend_classifications : "classified_as"
    topics ||--o{ opportunity_scores : "scored_by"
    topics ||--o{ research_reports : "summarised_in"

    semantic_clusters ||--o{ cluster_memberships : "contains"
    topics ||--o{ cluster_memberships : "member_of"
    embeddings ||--o{ topics : "represents"
    embeddings ||--o{ keywords : "represents"
    semantic_relationships }o--|| topics : "links"

    product_categories ||--o{ topics : "categorises"
    seasonal_events ||--o{ semantic_relationships : "anchors"

    workflow_executions ||--o{ ai_executions : "orchestrates"
    prompt_versions ||--o{ ai_executions : "uses"
    model_configs ||--o{ ai_executions : "runs_on"
    workflow_executions ||--o{ research_reports : "produces"

    collection_jobs ||--o{ data_quality_records : "audited_by"
```

---

## 2. Normalisation & Design Rationale

- **3NF Core Entities:** Reference entities (`providers`, `geographic_markets`, `product_categories`, `keywords`, `topics`) are normalised to eliminate update anomalies.
- **Controlled Denormalisation:** `raw_observations.raw_payload` uses `JSONB` to preserve heterogeneous upstream responses without schema churn; `research_reports.snapshot_json` freezes the exact score/trend state at publication time for historical reproducibility.
- **Primary Keys:** `UUID` (v7 or v4) for distributed/job-safe uniqueness, or `BIGINT GENERATED ALWAYS AS IDENTITY` for high-volume `normalized_observations`.

---

## 3. Core Entity Specifications

| Entity | Purpose | Key Attributes | PK / FKs | Key Indexes | Retention |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `providers` | Registered data provider definitions | `code`, `name`, `tier`, `capabilities_json`, `is_enabled` | PK: `id` | Unique(`code`) | Permanent |
| `provider_configs` | Non-secret provider settings & schedules | `config_json`, `rate_limit_rpm`, `schedule_cron`, `health_status`, `last_health_at` | PK: `id`, FK: `provider_id` | Index(`provider_id`) | Permanent |
| `collection_jobs` | Execution log of ingestion runs | `background_job_id`, `attempt_number`, `status`, `started_at`, `finished_at`, `items_raw`, `items_norm`, `error_summary` | PK: `id`, FK: `provider_id`, `background_job_id` | Index(`provider_id`, `started_at DESC`), Unique partial(`background_job_id, attempt_number`) WHERE `background_job_id IS NOT NULL` | 2 years |
| `raw_observations` | Immutable Bronze payloads | `external_key`, `raw_payload` (`JSONB`), `payload_hash`, `collected_at` | PK: `id`, FK: `job_id`, `provider_id` | Index(`job_id`), GIN(`raw_payload`) | 180 days (archivable) |
| `normalized_observations` | Canonical Silver UTC time-series | `metric_name`, `metric_scale`, `value`, `granularity`, `observed_at`, `collected_at`, `revision_seq`, `is_current`, `supersedes_id` | PK: `id`, FK: `raw_id`, `provider_id`, `keyword_id`, `market_id` | Unique partial(`provider_id, keyword_id, market_id, metric_name, granularity, observed_at`) WHERE `is_current`; Index(`keyword_id, observed_at DESC`) | 5+ years |
| `content_evidence` | Canonical Silver RSS/Atom content evidence ([ADR-014](../decisions/ADR-014-content-evidence-separation.md)) | `feed_url`, `external_entry_id`, `entry_hash`, `title`, `canonical_url`, `summary_text`, `published_at`, `collected_at` | PK: `id`, FK: `raw_id`, `provider_id`, `job_id` | Unique(`provider_id, entry_hash`), Index(`published_at DESC`) | 2+ years |
| `keywords` | Canonicalised search/signal phrases | `canonical_text`, `surface_form`, `language_code` | PK: `id` | Unique(`canonical_text, language_code`) | Permanent |
| `topics` | Domain-agnostic market topics | `slug`, `title`, `description`, `status` | PK: `id`, FK: `category_id` | Unique(`slug`), GIN(`tsvector`) | Permanent |
| `topic_keywords` | Many-to-many topic-keyword map | `weight`, `source` | PK: `(topic_id, keyword_id)` | Index(`keyword_id`) | Permanent |
| `entities` | Extracted nouns/brands/styles/materials | `entity_type`, `canonical_name`, `metadata_json` | PK: `id` | Unique(`entity_type, canonical_name`) | Permanent |
| `embeddings` | Vector representations (`pgvector`) | `subject_type`, `subject_id`, `model_name`, `model_version`, `dimensions`, `vector` (`VECTOR`) | PK: `id` | Partial/expression HNSW(`(vector::vector(384)) vector_cosine_ops`) per active model, Unique(`subject_type, subject_id, model_name, model_version`) | Tied to subject |
| `semantic_clusters` | Grouped topic/keyword themes | `label`, `algorithm`, `algorithm_version`, `coherence_score`, `created_at` | PK: `id` | Index(`created_at DESC`) | Versioned |
| `cluster_memberships` | Cluster-to-topic/keyword assignment | `distance_to_centroid`, `membership_prob` | PK: `(cluster_id, subject_type, subject_id)` | Index(`subject_id`) | Tied to cluster |
| `semantic_relationships` | Typed, evidence-backed semantic edges | `source_type`, `source_id`, `target_type`, `target_id`, `relation_type`, `confidence`, `evidence_json`, `provenance_job_id` | PK: `id` | Index(`source_id, relation_type`), Index(`target_id, relation_type`) | Permanent |
| `geographic_markets` | ISO country/region market scopes | `country_code`, `region_code`, `name`, `currency_code` | PK: `id` | Unique(`country_code, region_code`) | Permanent |
| `product_categories` | Configurable domain taxonomy | `domain`, `name`, `parent_id` | PK: `id`, FK: `parent_id` | Index(`domain, parent_id`) | Permanent |
| `seasonal_events` | Recurring calendar/retail anchors | `name`, `month_start`, `day_start`, `lead_time_days`, `market_id` | PK: `id`, FK: `market_id` | Index(`month_start`) | Permanent |
| `trend_classifications` | Deterministic trend labels & metrics | `window_code`, `classification`, `confidence`, `metrics_json`, `analytics_version`, `computed_at` | PK: `id`, FK: `topic_id`, `market_id` | Index(`topic_id, computed_at DESC`) | 2 years |
| `opportunity_scores` | Deterministic 0–100 scores & breakdowns | `total_score`, `confidence`, `formula_version`, `dimensions_json`, `missing_dimensions`, `computed_at` | PK: `id`, FK: `topic_id`, `market_id` | Index(`total_score DESC`), Index(`topic_id, computed_at DESC`) | 2 years |
| `research_reports` | Generated JSON/Markdown reports | `title`, `status` (`draft`, `pending_review`, `approved`, `rejected`), `markdown_body`, `snapshot_json`, `approved_by`, `approved_at` | PK: `id`, FK: `topic_id`, `workflow_execution_id` | Index(`topic_id, status`) | Permanent |
| `model_configs` | Registered LLM/embedding configs | `provider`, `model_name`, `tier`, `max_tokens`, `cost_per_1m_in`, `cost_per_1m_out` | PK: `id` | Unique(`provider, model_name`) | Permanent |
| `prompt_versions` | Versioned prompt templates | `prompt_key`, `version`, `sha256_hash`, `template_text`, `is_active` | PK: `id` | Unique(`prompt_key, version`) | Permanent |
| `workflow_executions` | LangGraph run state & metadata | `graph_name`, `thread_id`, `status`, `started_at`, `finished_at`, `error_message` | PK: `id`, FK: `topic_id` | Unique(`thread_id`), Index(`status`) | 2 years |
| `ai_executions` | Per-LLM-call telemetry & cost log | `input_tokens`, `output_tokens`, `estimated_cost_usd`, `latency_ms`, `validation_passed` | PK: `id`, FK: `workflow_execution_id`, `model_config_id`, `prompt_version_id` | Index(`workflow_execution_id`), Index(`created_at DESC`) | 2 years |
| `background_jobs` | PostgreSQL `FOR UPDATE SKIP LOCKED` job queue | `job_type`, `payload_json`, `status`, `priority`, `scheduled_for`, `locked_by`, `locked_at`, `lease_expires_at`, `attempts`, `max_attempts`, `idempotency_key` | PK: `id` | Partial Index(`priority DESC, scheduled_for ASC`) WHERE `status IN ('pending', 'retry_scheduled')`, Unique(`idempotency_key`) WHERE `idempotency_key IS NOT NULL` | 90 days |
| `data_quality_records` | Validation checks & anomaly flags | `check_name`, `severity`, `passed`, `details_json`, `recorded_at` | PK: `id`, FK: `job_id` | Index(`job_id, severity`) | 1 year |
| `audit_events` | Security & operational audit trail | `actor`, `action`, `resource_type`, `resource_id`, `metadata_json`, `occurred_at` | PK: `id` | Index(`occurred_at DESC`), Index(`resource_type, resource_id`) | 2+ years |
