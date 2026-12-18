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
