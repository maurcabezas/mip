# ADR-014: Separate Content Evidence Storage from Numerical Observations

- **Status:** Approved (Phase 2)

## Context
MIP ingests both numerical time-series signals (Wikimedia Pageviews, Google Trends CSV exports, synthetic sample metrics) and qualitative content signals (Public RSS/Atom feed entries).

## Problem
Forcing RSS/Atom articles into `normalized_observations` would require inventing synthetic metric values, metric scales, and granularities, polluting deterministic time-series analytics.

## Options Considered
1. **Store RSS entries in `normalized_observations` with dummy values:** Breaks `metric_scale` integrity and pollutes trend/seasonal queries.
2. **Create a dedicated Silver `content_evidence` table:** Preserves clean separation between numerical time-series and qualitative content evidence.

## Decision
Approve a dedicated Silver **`content_evidence`** table for RSS/Atom entries, keeping `normalized_observations` strictly for numerical time-series:
- `content_evidence` stores feed URL (with sensitive query parameters redacted), external entry ID, `entry_hash` (`(provider_id, entry_hash)` unique deduplication), title, canonical URL, sanitised plain-text summary, categories, and UTC `published_at`/`collected_at`.
- **RSS Privacy & Bronze Handling:** Incidental author names, emails, and raw HTML/scripts are stripped **before** persisting both sanitised Bronze payloads (`raw_observations`) and Silver `content_evidence` rows; sensitive feed URL query parameters (`token`, `key`, `secret`, `auth`, `sig`, etc.) are redacted.

## Rationale
Maintains strict `metric_scale` discipline for Phase 4 deterministic analytics while allowing Phase 5 semantic clustering (`embeddings.subject_id` / `semantic_relationships.evidence_json`) to reference `content_evidence.id` directly.

## Consequences
- **Positive:** Zero synthetic metric pollution; clean PII minimisation; Phase 5 semantic-ready.
- **Negative:** Adds one Silver table (`content_evidence`) to `0002_data_ingestion`.
