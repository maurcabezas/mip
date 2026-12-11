"""Deterministic seasonality analysis with strict >=24-month guardrail (MIP-ANL-001)."""

from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from mip.analytics.config import AnalyticsThresholds
from mip.analytics.timeseries import ObservationPoint


class SeasonalityResult(BaseModel):
    """Deterministic seasonal decomposition summary."""

    is_seasonal: bool = False
    seasonal_strength: float = 0.0
    period: Literal["annual_12m", "none"] = "none"
    cycles_observed: int = 0
    peak_months: list[int] = Field(default_factory=list)
    lead_in_months: list[int] = Field(default_factory=list)
    single_cycle_candidate: bool = False
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] = "INSUFFICIENT"
    reason: str = ""


def analyze_seasonality(
    points: list[ObservationPoint],
    *,
    coverage_ratio: float,
    thresholds: AnalyticsThresholds | None = None,
) -> SeasonalityResult:
    """Detect recurring annual seasonality only when >= 24 months & >= 2 cycles exist."""
    cfg = thresholds or AnalyticsThresholds()
    if not points or coverage_ratio < cfg.min_coverage_ratio:
        return SeasonalityResult(
            confidence="INSUFFICIENT",
            reason="Insufficient observation coverage for seasonality analysis.",
        )

    ordered = sorted(points, key=lambda p: p.observed_at)
    span_days = (ordered[-1].observed_at - ordered[0].observed_at).total_seconds() / 86400.0

    # Aggregate into UTC (year, month) buckets to prevent missing-day bias.
    ym_buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for p in ordered:
        ym_buckets[(p.observed_at.year, p.observed_at.month)].append(p.value)

    ym_means = {ym: float(statistics.fmean(vals)) for ym, vals in ym_buckets.items()}
    distinct_months = len(ym_means)
    min_span_days = (cfg.min_seasonality_months - 1) * 28.0

    if distinct_months < cfg.min_seasonality_months or span_days < min_span_days:
        # Check if a single cycle has an isolated spike (candidate only, never Seasonal).
        vals = list(ym_means.values())
        candidate = False
        if len(vals) >= 6:
            med = float(statistics.median(vals))
            if med > cfg.baseline_epsilon and max(vals) >= med * 1.75:
                candidate = True
        return SeasonalityResult(
            is_seasonal=False,
            cycles_observed=max(0, distinct_months // 12),
            single_cycle_candidate=candidate,
            confidence="INSUFFICIENT",
            reason=(
                f"Requires >= {cfg.min_seasonality_months} months "
                f"(observed {distinct_months} months)."
            ),
        )

    # Group by calendar year to verify >= 2 complete cycles and peak consistency.
    by_year: dict[int, dict[int, float]] = defaultdict(dict)
    for (year, month), val in ym_means.items():
        by_year[year][month] = val

    complete_years = sorted(y for y, months in by_year.items() if len(months) >= 10)
    if len(complete_years) < cfg.min_seasonality_cycles:
        return SeasonalityResult(
            is_seasonal=False,
            cycles_observed=len(complete_years),
            confidence="INSUFFICIENT",
            reason=(
                f"Requires >= {cfg.min_seasonality_cycles} complete annual cycles "
                f"(found {len(complete_years)})."
            ),
        )

    # Simple additive seasonal-remainder decomposition around overall/year mean.
    month_residuals: dict[int, list[float]] = defaultdict(list)
    for year in complete_years:
        year_mean = float(statistics.fmean(by_year[year].values()))
        for month, val in by_year[year].items():
            month_residuals[month].append(val - year_mean)

    seasonal_component = {
        m: float(statistics.fmean(resids)) for m, resids in month_residuals.items()
    }
    sr_values: list[float] = []
    r_values: list[float] = []
    for year in complete_years:
        year_mean = float(statistics.fmean(by_year[year].values()))
        for month, val in by_year[year].items():
            sr = val - year_mean
            s_m = seasonal_component[month]
            sr_values.append(sr)
            r_values.append(sr - s_m)

    var_sr = float(statistics.pvariance(sr_values)) if len(sr_values) > 1 else 0.0
    var_r = float(statistics.pvariance(r_values)) if len(r_values) > 1 else 0.0
    strength = max(0.0, 1.0 - (var_r / var_sr)) if var_sr > cfg.baseline_epsilon else 0.0

    # Check peak-month consistency (+/- 1 month across complete cycles).
    peak_months_per_year = [max(by_year[y], key=lambda m: by_year[y][m]) for y in complete_years]
    consistent_peaks = True
    base_peak = peak_months_per_year[0]
    for pm in peak_months_per_year[1:]:
        circ_dist = min(abs(pm - base_peak), 12 - abs(pm - base_peak))
        if circ_dist > 1:
            consistent_peaks = False
            break

    top_months = sorted(seasonal_component, key=lambda m: seasonal_component[m], reverse=True)[:2]
    lead_in = sorted({((m - 2) % 12) + 1 for m in top_months})

    is_seasonal = strength >= cfg.seasonal_strength_threshold and consistent_peaks
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] = (
        "HIGH"
        if is_seasonal and len(complete_years) >= 2
        else ("LOW" if strength >= 0.4 else "MEDIUM")
    )
    reason = (
        f"Recurring annual pattern across {len(complete_years)} cycles (F_S={strength:.2f})."
        if is_seasonal
        else f"Seasonal strength F_S={strength:.2f} or peak consistency below threshold."
    )
    return SeasonalityResult(
        is_seasonal=is_seasonal,
        seasonal_strength=round(strength, 4),
        period="annual_12m" if is_seasonal else "none",
        cycles_observed=len(complete_years),
        peak_months=sorted(top_months) if is_seasonal else [],
        lead_in_months=lead_in if is_seasonal else [],
        single_cycle_candidate=False,
        confidence=confidence,
        reason=reason,
    )
