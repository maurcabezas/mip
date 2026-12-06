# Trend Analytics & Seasonal Intelligence Methodology

- **Document ID:** `MIP-ANL-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Four-Layer Epistemic Separation

MIP enforces strict separation between four distinct layers of information in all data models, API responses, and reports:

1. **Historical Observations:** Immutable, timestamped measurements from providers (`normalized_observations`).
2. **Statistical Calculations:** Deterministic metrics computed by versioned Python functions (`analytics_version`).
3. **Statistical Forecasts:** Extrapolations with explicit prediction intervals (e.g., 80% / 95% bands), never presented as guaranteed future demand.
4. **AI-Generated Interpretations:** Optional LLM narrative synthesis grounded strictly in Layers 1–3.

---

## 2. Relative Search-Interest Index Rules

- Providers like Google Trends (Web UI CSV or Alpha API) return **relative search-interest indices (0–100)**, where 100 represents peak interest within the specific query's geography and time window.
- **MIP SHALL NEVER interpret Google Trends scores as absolute search volumes** (e.g., never translate a score of `75` into "75,000 searches/month").
- Web UI CSV exports from separate queries cannot be directly added or averaged without an anchor-term calibration or within-series percentage-change transformation (`growth_rate`, `yoy_delta`).

---

## 3. Analysis Windows & Applicable Metrics

| Window | Minimum Coverage (`>= 80%` non-missing) | Primary Metrics Computed |
| :--- | :--- | :--- |
| `30d` | `>= 24` daily points | Short-term EMA, 30d momentum, recent anomaly detection |
| `90d` | `>= 10` weekly or `72` daily points | 90d growth rate, SMA(30)/SMA(90) crossover, change-point check |
| `6m` | `>= 21` weekly points | Medium-term slope, volatility (CV), acceleration |
| `12m` | `>= 42` weekly or `10` monthly points | Annualised slope, evergreen stability check, YoY baseline |
| `24m` | `>= 84` weekly or `20` monthly points | **Minimum required for reliable Seasonal classification** (`>= 2` annual cycles), YoY comparison |
| `5y` | `>= 208` weekly or `48` monthly points | Long-horizon structural trend, multi-cycle peak consistency, ETS/Seasonal Naive forecasting |

---

## 4. Statistical Methods

- **Moving Averages:** Simple Moving Average (SMA) and Exponential Moving Average (EMA) to smooth weekly noise.
- **Year-on-Year (YoY) Comparison:** Compares equivalent calendar periods $(t \text{ vs } t - 52\text{w})$ to neutralize seasonal bias when evaluating true growth.
- **Growth Rate & Momentum:** Robust linear/Theil-Sen slope over normalised series; momentum measured as recent 90d slope minus prior 90d slope.
- **Volatility:** Coefficient of Variation ($\text{CV} = \sigma / \mu$) and rolling standard deviation of detrended residuals.
- **Seasonal Decomposition:** STL (Seasonal-Trend decomposition using LOESS) yielding seasonal strength $F_S = \max(0, 1 - \frac{\text{Var}(R_t)}{\text{Var}(S_t + R_t)})$.
- **Peak Detection:** Prominence-based local maxima detection on the seasonal component to identify peak months and lead-in windows (e.g., 4–8 weeks pre-peak).
- **Change-Point & Anomaly Detection:** CUSUM / PELT for structural regime shifts; Modified Z-score (MAD) on STL residuals for single-event spikes.
- **Forecasting:** Baseline **Seasonal Naive** and **Exponential Smoothing (ETS)** with 80%/95% prediction intervals; optional Prophet only if validated in Phase 4+.

---

## 5. Deterministic Trend Classifications

Evaluated in strict priority order:

| Classification | Quantitative Criteria | Minimum History |
| :--- | :--- | :--- |
| **Unclassified** | Fails minimum coverage, `< 10` observations, or all-zero series. | Any |
| **Seasonal** | $F_S \ge 0.60$, consistent peak month/week across cycles ($\pm 4$ weeks), AND **at least 2 complete annual cycles**. | **`>= 24 months`** |
| **Event-driven** | Isolated residual spike ($\text{MAD z-score} \ge 3.5$) lasting `<= 4` weeks without sustained post-spike baseline lift, OR single-cycle peak lacking 24m verification. | `>= 90 days` |
| **Emerging** | Sustained positive 90d/6m slope ($\ge +15\%$ vs prior baseline), positive momentum, and recent change-point upward without being purely seasonal. | `>= 90 days` |
| **Declining** | Sustained negative 6m/12m slope ($\le -15\%$) and negative YoY delta (when `>= 12m` available). | `>= 6 months` |
| **Evergreen** | Non-zero median demand, $\text{CV} \le 0.35$, $F_S < 0.40$, and flat/mildly positive slope ($|\text{slope}| < 15\%$ / yr). | `>= 12 months` |
| **Volatile** | High detrended dispersion ($\text{CV} > 0.60$) without consistent annual seasonality or sustained directional trend. | `>= 6 months` |

> [!IMPORTANT]
> **Single-Cycle Guardrail:** MIP **shall never** classify a topic as reliably `Seasonal` based on a single annual cycle (`< 24 months`). Single-year peaks are tagged `Event-driven` or `Unclassified` with `LOW` confidence until a second annual cycle confirms recurrence.

---

## 6. Confidence Levels

- **`HIGH`:** `>= 24 months` coverage (`>= 90%` complete), `>= 2` independent providers, consistent signal direction.
- **`MEDIUM`:** `>= 6–12 months` coverage (`>= 80%` complete) or single strong provider.
- **`LOW`:** `90 days – 6 months` coverage, or single-cycle seasonal candidate, or elevated missingness.
- **`INSUFFICIENT`:** `< 90 days` or `< 80%` coverage -> classification forced to `Unclassified`.
