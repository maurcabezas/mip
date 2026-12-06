# Data Lifecycle Management

- **Document ID:** `MIP-DATA-006`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Data Lifecycle Flow

```mermaid
flowchart LR
    c["1. Collection (Providers / CSV)"]
    v["2. Validation (Schema & Quality Gates)"]
    n["3. Normalisation (UTC, Dedupe, Scale Tags)"]
    s["4. Storage (PostgreSQL Bronze/Silver)"]
    e["5. Enrichment (Embeddings & Semantic Edges)"]
    a["6. Analysis (Trends, Opportunity, Reports)"]
    r["7. Archiving / Deletion (Retention Policies)"]

    c --> v --> n --> s --> e --> a --> r
```

---

## 2. Stage Policies & Retention

| Data Tier / Table | Retention Target | Archival / Deletion Action |
| :--- | :--- | :--- |
| `raw_observations` (Bronze) | 180 days hot | Export older payloads to compressed JSONL/Parquet archive volume, then prune from hot DB while retaining `collection_jobs` metadata. |
| `normalized_observations` (Silver) | 5+ years | Retained hot to support 5-year longitudinal trend & multi-cycle seasonal analysis. |
| `trend_classifications`, `opportunity_scores` | 2 years | Older snapshots pruned after retaining latest per-quarter milestone or report-linked snapshot. |
| `research_reports` | Permanent | Frozen `snapshot_json` ensures published reports remain self-contained even if raw payloads are archived. |
| `ai_executions`, `data_quality_records` | 1–2 years | Aggregated monthly cost/quality summaries retained; detailed rows purged on schedule. |

**PII Minimisation:** MIP ingests market-level demand signals, not personal user profiles. Any incidental author/handle strings in public RSS or optional social feeds are stripped or never persisted in analytical tables.
