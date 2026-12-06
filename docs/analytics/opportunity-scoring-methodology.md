# Opportunity Scoring Methodology

- **Document ID:** `MIP-ANL-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Core Principles

- **100% Deterministic:** Opportunity scores (`0–100`) are computed strictly by versioned Python formulas (`formula_version = "v1.0"`). LLMs **never** invent, adjust, or override scores.
- **No Silent Defaults for Missing Competition:** When competition data (e.g., Etsy listing density, Amazon catalog saturation) is unavailable because optional providers are disabled, Competition **must remain `UNKNOWN` (`null`)**. MIP **never** treats missing competition as low competition.
- **Full Explainability:** Every score stores its exact raw inputs, normalised sub-scores, applied weights, missing dimensions, and confidence.

---

## 2. Scoring Dimensions & Default Weights

| Dimension | Key | Default Weight ($w_i$) | Input Signals & Normalisation (`0–100`) |
| :--- | :--- | :---: | :--- |
| **Search Demand** | `demand` | `0.20` | Percentile rank / log-normalised recent median interest across active providers. |
| **Growth Momentum** | `momentum` | `0.15` | Clipped 90d/6m growth & acceleration mapped linearly to `0–100`. |
| **Seasonality Fit** | `seasonality_fit` | `0.10` | Bonus for predictable multi-cycle peaks with actionable lead-in window (neutral `50` for Evergreen). |
| **Evergreen Potential** | `evergreen` | `0.15` | Inverse of detrended CV + baseline persistence over `>= 12m`. |
| **Competition** | `competition` | `0.15` | Inverse saturation score from optional marketplace APIs. **`null` (`UNKNOWN`) if unavailable.** |
| **Commercial Relevance** | `commercial` | `0.10` | Presence of buyer-intent modifiers / product-format entities. |
| **Product Suitability** | `suitability` | `0.05` | Domain taxonomy match score (configurable per domain profile). |
| **Geographic Demand** | `geo_demand` | `0.05` | Breadth/concentration across target `geographic_markets`. |
| **Evidence Quality** | `evidence` | `0.05` | Provider count, historical depth, and data quality pass rate. |

---

## 3. Mathematical Formula & Missing-Data Handling

Let $A \subseteq \{1, \dots, 9\}$ be the set of dimensions with non-null normalised scores $s_i \in [0, 100]$. If any optional dimension (such as `competition`) is `UNKNOWN` (`null`), its weight is excluded and the remaining available weights are proportionally re-normalised:

$$
w'_i = \frac{w_i}{\sum_{j \in A} w_j} \quad \forall i \in A
$$

The deterministic Opportunity Score $S \in [0, 100]$ is:

$$
S = \sum_{i \in A} w'_i \cdot s_i
$$

**Minimum Viable Dimensions Gate:** If `demand` or `evidence` is missing, or if $\sum_{j \in A} w_j < 0.50$, the score is withheld (`total_score = null`, `confidence = 'INSUFFICIENT'`).

**Confidence Penalty for Missing Competition:** Whenever `competition` is `UNKNOWN`, `confidence` is capped at `MEDIUM` (cannot reach `HIGH`) and `"competition"` is explicitly listed in `missing_dimensions`.

---

## 4. Score Interpretation & Explainability Contract

| Score Band | Interpretation |
| :--- | :--- |
| `80 – 100` | Strong Opportunity (requires `HIGH` or `MEDIUM` confidence before acting) |
| `60 – 79` | Promising Opportunity (validate missing dimensions or seasonal timing) |
| `40 – 59` | Moderate / Niche Opportunity |
| `0 – 39` | Weak or Declining Signal |

**Explainability JSON Payload (`dimensions_json`):** Every persisted row in `opportunity_scores` stores `formula_version`, `raw_inputs`, `normalized_subscores`, `effective_weights`, `missing_dimensions` (e.g., `["competition"]`), `confidence`, and `evidence_ids`.
