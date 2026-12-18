# Niche Comparisons API & Snapshot Semantics (Phase 6.2.2)

This document describes the persistence layer and authenticated API endpoints for deterministic niche comparisons in MIP. The pure comparison domain lives in `src/mip/niches/comparison.py` (`COMPARISON_VERSION = "v1.0"`).

---

## 1. Endpoints

All endpoints are mounted under `/api/v1/niches`, require authentication (`require_auth`), and execute synchronously. Comparison routes are registered **before** `/{niche_id}` to prevent path collisions.

| Method | Path | Description | Success |
| --- | --- | --- | --- |
| `POST` | `/api/v1/niches/comparisons` | Create and persist an immutable comparison snapshot | `201 Created` |
| `GET` | `/api/v1/niches/comparisons` | List comparison snapshots (paginated, filterable) | `200 OK` |
| `GET` | `/api/v1/niches/comparisons/{comparison_id}` | Retrieve a single comparison snapshot by UUID | `200 OK` |

---

## 2. Request & Response Structures

### Create comparison (`POST /api/v1/niches/comparisons`)

Request body (`CreateNicheComparisonRequest`):
```json
{
  "niche_ids": [
    "11111111-1111-1111-1111-111111111111",
    "22222222-2222-2222-2222-222222222222"
  ]
}
```

Response (`201 Created`, `NicheComparisonResponse`):
```json
{
  "id": "33333333-3333-3333-3333-333333333333",
  "comparison_version": "v1.0",
  "compatibility_status": "comparable",
  "confidence": "HIGH",
  "contains_synthetic_data": true,
  "contains_real_data": false,
  "data_origin": "synthetic_only",
  "winner_slug": "alpha",
  "candidate_niche_ids": [
    "11111111-1111-1111-1111-111111111111",
    "22222222-2222-2222-2222-222222222222"
  ],
  "compared_slugs": ["alpha", "beta"],
  "source_run_ids": ["44444444-4444-4444-4444-444444444444"],
  "scoring_versions": {
    "11111111-1111-1111-1111-111111111111": "v1.0",
    "22222222-2222-2222-2222-222222222222": "v1.0"
  },
  "result": { "...": "full serialized NicheComparisonResult" },
  "created_at": "2026-12-18T21:00:00Z"
}
```

---

## 3. Pagination & Filtering

`GET /api/v1/niches/comparisons` supports:
- `compatibility_status`: optional (`comparable`, `partially_comparable`, `not_comparable`).
- `data_origin`: optional (`synthetic_only`, `real_only`, `mixed`).
- `limit`: integer `1..200` (default `50`).
- `offset`: integer `>= 0` (default `0`).

Results are ordered deterministically by `created_at DESC, id DESC`.

---

## 4. Compatibility Statuses

| Status | Meaning |
| --- | --- |
| `comparable` | All compared niches share the same `metric_name`, `metric_scale`, `granularity`, `provider_code`, `market_code`, `window_code`, `scoring_version`, `scoring_config`, and identical analysis date bounds (when provided). |
| `partially_comparable` | Metric series type matches, but provider, market, analysis window, scoring version/config, or date bounds differ or only partially overlap. |
| `not_comparable` | `metric_name`, `metric_scale`, or `granularity` differ across candidates. The comparison is still persisted and returned with `201 Created` so incompatibility reasons remain auditable. |

---

## 5. Winner Interpretation

- `winner_slug` is populated only for `niche_score` when `compatibility_status == "comparable"`, all compared niches have non-null scores, and there is a **unique** maximum score.
- **Tied scores**: `winner_slug` is `null` with note `"Tied niche_score; no single winner."`.
- **Partially comparable / not comparable / missing score**: `winner_slug` is `null`.
- Structural similarity (`topic_jaccard`) never affects opportunity ranking or `winner_slug`.

---

## 6. Provenance

Aggregated across all compared candidates:
- `synthetic_only`: all candidates contain synthetic data only.
- `real_only`: all candidates contain real data only.
- `mixed`: candidates include both synthetic and real data.

Relative indices (such as Google Trends `interest_index`) must not be interpreted as absolute search volume or proof of commercial demand.

---

## 7. Immutable Snapshots & Versioning

- Stored in `niche_comparisons` (migration `0007_niche_comparisons`).
- Append-only: there are no `PUT`, `PATCH`, or recalculation endpoints.
- Each snapshot records `comparison_version`, `source_run_ids_json`, `scoring_versions_json`, and the complete `result_json` payload.

---

## 8. Source Deletion & Historical Auditability

`niche_comparisons` intentionally stores `candidate_niche_ids_json` and `source_run_ids_json` as JSONB arrays with **no hard foreign keys** to `niche_candidates` or `niche_discovery_runs`. Deleting a source discovery run or candidate does not delete or mutate historical comparison snapshots.

---

## 9. Error Responses & Validation Rules

| Condition | HTTP Status |
| --- | --- |
| Fewer than 2 `niche_ids` | `422 Unprocessable Entity` |
| Duplicate `niche_ids` or duplicate candidate `slug` values | `422 Unprocessable Entity` |
| One or more `niche_ids` do not exist (lists missing IDs) | `404 Not Found` |
| Candidate belongs to a non-`succeeded` discovery run | `422 Unprocessable Entity` |
| Discovery run has missing or invalid stored `config_json` | `422 Unprocessable Entity` |
| Incompatible candidates | `201 Created` (`compatibility_status = "not_comparable"`, `winner_slug = null`) |

---

## 10. Dashboard Workflow (Phase 6.2.3)

The **Niche Comparisons** tab (immediately after **Niche Discovery**) communicates exclusively through `MIPApiClient`:

- **Candidate selection**: `st.multiselect` over persisted candidates (`GET /api/v1/niches?limit=200`). Cross-run selection is supported; each label shows title, market, short run ID, and provenance.
- **Comparison creation**: Clicking `Compare Niches` (disabled when fewer than 2 niches are selected or while submitting) calls `POST /api/v1/niches/comparisons` and selects the newly created snapshot ID.
- **Result viewer**: Renders the persisted `NicheComparisonResponse` directly (never recomputing), showing provenance warnings, compatibility status/notes, confidence, winner (`None` when tied or incomparable), dimension comparison table, structural topic similarity table (explicitly labeled as not commercial opportunity), and audit metadata (`source_run_ids`, `candidate_niche_ids`, `scoring_versions`).
- **Comparison history**: Filterable by `compatibility_status` and `data_origin`. Uses honest **limit-plus-one** pagination (`limit=21` for a page size of `20`), resetting `offset` to `0` whenever filters change. Historical snapshots survive source deletion.
