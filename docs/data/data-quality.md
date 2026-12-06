# Data Quality Framework

- **Document ID:** `MIP-DATA-005`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Quality Dimensions

| Dimension | Definition in MIP | Automated Enforcement |
| :--- | :--- | :--- |
| **Completeness** | Coverage of expected timestamps across a target window (`30d`..`5y`). | Coverage ratio computed prior to analytics; topics below threshold marked `INSUFFICIENT` confidence. |
| **Timeliness** | Freshness relative to provider cadence (`collected_at - max(observed_at)`). | Stale-source warnings surfaced in `provider_configs.health_status` and report metadata. |
| **Validity** | Schema conformance, non-NaN finite numeric values, valid ISO market codes, valid `metric_scale`. | Pydantic v2 validation before writing `normalized_observations`. |
| **Uniqueness** | Absence of duplicate observations for identical `(provider, keyword, market, metric, granularity, observed_at)`. | Unique partial index + deterministic `payload_hash` check. |
| **Consistency** | Scale compatibility (e.g., never mixing `0–100` relative index with raw counts without explicit normalisation). | `metric_scale` enum enforced at storage and analytics entry points. |
| **Provenance Integrity** | Every normalised, semantic, and score record traces to source job/provider IDs. | Foreign-key constraints (`NOT NULL` on `provider_id`, `raw_id` / `job_id`). |

---

## 2. Validation Gates & Quality Records

1. **Ingestion Gate (Bronze -> Silver):** Rejects malformed payloads, logs row-level errors to `data_quality_records` (`severity = 'error' | 'warning'`), and quarantines bad records without aborting valid rows in the same batch.
2. **Pre-Analytics Gate:** Verifies minimum observation count, non-constant variance, and gap ratio before running STL decomposition or opportunity scoring.
3. **Anomaly vs. Corruption:** Negative pageviews or timestamps in the future (`observed_at > now() + 1h`) are rejected as **data corruption**; valid sudden spikes (e.g., viral news) are preserved and flagged by the analytics engine as statistical anomalies (`Event-driven` / `Volatile`).
