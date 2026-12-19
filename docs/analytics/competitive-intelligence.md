# Competitive Intelligence Domain (Phase 6.3.1)

Pure Python, deterministic domain package under `src/mip/competitors/` (`COMPETITIVE_DOMAIN_VERSION = "v1.0"`). No SQLAlchemy, FastAPI, Streamlit, HTTP, LLM, or filesystem dependencies.

## 1. Competitor Identity
`CompetitorIdentity` stores `canonical_name`, `platform_code`, optional `external_id`, `normalized_domain`, `website_url`, and `metadata`.
`compute_identity_key()` assigns keys deterministically in priority order:
1. `platform_code:id:<external_id>` (`confirmed_identity=True`)
2. `platform_code:domain:<normalized_domain>` (`confirmed_identity=True`)
3. `platform_code:name:<slug>` (`confirmed_identity=False`, potential duplicate candidate only)

## 2. Listing Observations & Provenance
`ListingObservation` is immutable (`frozen=True`). Changes to price, title, or availability are represented as new observations with distinct `observation_id` values.
- `observed_at` and `collected_at` must be timezone-aware.
- `source_type` and `source_ref` are mandatory.
- `summarize_provenance()` aggregates `synthetic_only`, `real_only`, or `mixed`.

## 3. Deterministic Metrics
- **Asking-price distribution (`compute_price_distributions`)**: `count`, `minimum`, `p25`, `median`, `p75`, `maximum`, grouped strictly by `(currency, price_type)`. Missing prices are excluded (never zero-filled). Asking prices are never presented as transaction prices.
- **Catalogue characteristics (`compute_catalogue_characteristics`)**: Unique observed listings, categories, and attribute-key coverage (`is_observed_sample_only=True`).
- **Listing changes (`compute_listing_changes`)**: `newly_observed`, `no_longer_observed`, `price_changes`, `availability_changes` (`absence_implies_removal=False`).

## 4. Confidence Policy
`assess_evidence_confidence()` uses configurable thresholds in `CompetitiveMetricsConfig` (default: `LOW >= 3`, `MEDIUM >= 10` & `>= 50%` priced, `HIGH >= 25` & `>= 80%` priced; `< 3` is `INSUFFICIENT`). Confidence measures evidence sufficiency only, not commercial opportunity.

---

## 5. Persistence & API (Phase 6.3.2)

Migration `0008_competitive_intelligence` (`down_revision = "0007_niche_comparisons"`) adds:
- `competitors` — persisted identities with partial unique index `uq_competitors_confirmed_identity_key` (`WHERE confirmed_identity = true`) so confirmed identities cannot duplicate while name-only candidates coexist for manual review.
- `competitor_listing_observations` — append-only observations using PostgreSQL `NUMERIC(18, 4)` for `asking_price`, composite foreign key `(competitor_id, platform_code)` with **`ON DELETE RESTRICT`** to preserve historical observations and guarantee platform consistency, unique `observation_key`, and check constraints requiring currency when a price is provided.

### Authenticated Endpoints (`/api/v1/competitors`)
| Method | Path | Purpose | Status |
| --- | --- | --- | --- |
| `POST` | `/api/v1/competitors` | Register competitor (returns `potential_duplicates` for name-only matches) | `201` / `409` / `422` |
| `GET` | `/api/v1/competitors` | List competitors (`platform_code`, `confirmed_identity`, `limit`, `offset`) | `200` |
| `GET` | `/api/v1/competitors/{competitor_id}` | Competitor details + `observation_count` | `200` / `404` |
| `POST` | `/api/v1/competitors/{competitor_id}/observations` | Append immutable listing observation | `201` / `404` / `409` / `422` |
| `GET` | `/api/v1/competitors/{competitor_id}/observations` | List observations (`source_type`, `is_synthetic`, `observed_after`, `observed_before`, `limit`, `offset`) | `200` / `404` |

---

## 6. CSV Import & Provenance Pipeline (Phase 6.3.3)

Migration `0009_competitor_csv_imports` (`down_revision = "0008_competitive_intelligence"`) adds `competitor_csv_imports`.
- **Two-stage workflow**: `POST /api/v1/competitors/imports/preview` parses & validates UTF-8 CSV (max 2 MB, max 2,000 rows) without writing any observations; `POST /api/v1/competitors/imports/{import_id}/confirm` locks the import row with `SELECT ... FOR UPDATE`, inserts accepted observations with `source_type='csv_import'` and default `source_ref='csv:<import_id>:row:<n>'`, and marks the import `confirmed` in one transaction.
- **Competitor resolution**: Supports `competitor_id`, `competitor_external_id`, and `competitor_domain`. Never resolves by name similarity and never creates or merges competitors.
- **Retention**: The original raw CSV file is not retained; only the sanitised filename, SHA-256 checksum, summary counts, validated preview payload, and row-level errors are persisted.

---

## 7. Dashboard Workflow (Phase 6.3.5)

The **Competitive Intelligence** tab (immediately after **Niche Comparisons**) communicates exclusively through `MIPApiClient`:
- **Competitor Explorer**: Filter by `platform_code` and identity status (`Confirmed` / `Name candidate`), and browse paginated listing observations showing `asking_price`, `currency`, `price_type`, provenance, and `observed_at`.
- **Landscape Snapshots**: Create immutable snapshots with duplicate-submission protection, browse history with provenance/confidence filters and honest limit-plus-one pagination (`limit=21`, page size `20`), and download server-generated JSON and Markdown exports directly.
- **Disclaimers**: Prominent synthetic/mixed provenance warnings are displayed; asking prices are explicitly labelled as asking prices (not transaction prices).
