"""Deterministic topic trend classification in strict priority order (MIP-ANL-001)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from mip.analytics.config import AnalyticsThresholds
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.timeseries import TimeSeriesMetrics

TrendLabel = Literal[
    "Unclassified",
    "Seasonal",
    "Event-driven",
    "Emerging",
    "Rising",
    "Declining",
    "Evergreen",
    "Stable",
    "Volatile",
]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]


class TrendClassificationResult(BaseModel):
    """Explainable deterministic topic classification."""

    classification: TrendLabel
    confidence: ConfidenceLevel
    reasons: list[str] = Field(default_factory=list)
    insufficient_data_reason: str | None = None


def classify_topic(
    ts: TimeSeriesMetrics,
    seasonality: SeasonalityResult,
    *,
    provider_count: int = 1,
    thresholds: AnalyticsThresholds | None = None,
) -> TrendClassificationResult:
    """Classify a topic using strict priority order from MIP-ANL-001."""
    cfg = thresholds or AnalyticsThresholds()
    reasons: list[str] = []

    if (
        ts.point_count < cfg.min_points
        or ts.coverage_ratio < cfg.min_coverage_ratio
        or ts.trend_direction == "insufficient"
    ):
        reason = (
            f"points={ts.point_count} (min {cfg.min_points}), "
            f"coverage={ts.coverage_ratio:.2f} (min {cfg.min_coverage_ratio:.2f})"
        )
        return TrendClassificationResult(
            classification="Unclassified",
            confidence="INSUFFICIENT",
            reasons=[reason],
            insufficient_data_reason=reason,
        )

    # Determine evidence confidence from historical span, coverage, and provider count.
    if ts.span_days >= 700 and ts.coverage_ratio >= 0.90 and provider_count >= 2:
        conf: ConfidenceLevel = "HIGH"
    elif ts.span_days >= 180 and ts.coverage_ratio >= cfg.min_coverage_ratio:
        conf = "MEDIUM"
    else:
        conf = "LOW"

    growth = ts.growth_rate_pct or 0.0
    cv = ts.volatility_cv or 0.0

    # 1. Seasonal (>= 24m verified)
    if seasonality.is_seasonal:
        reasons.append(seasonality.reason)
        return TrendClassificationResult(
            classification="Seasonal", confidence=conf, reasons=reasons
        )

    # 2. Event-driven (isolated spike or single-cycle seasonal candidate)
    if seasonality.single_cycle_candidate or (
        ts.outlier_count >= 1
        and ts.max_mad_zscore >= cfg.anomaly_mad_zscore
        and growth < cfg.emerging_min_growth_pct
    ):
        reasons.append("Isolated spike or single-cycle peak lacking 24-month verification.")
        return TrendClassificationResult(
            classification="Event-driven",
            confidence="LOW" if seasonality.single_cycle_candidate else conf,
            reasons=reasons,
        )

    # 3. Emerging
    if ts.span_days >= 80 and growth >= cfg.emerging_min_growth_pct and ts.momentum >= 0.0:
        reasons.append(f"Sustained growth {growth:.1f}% with non-negative momentum.")
        return TrendClassificationResult(
            classification="Emerging", confidence=conf, reasons=reasons
        )

    # 4. Rising
    if growth >= cfg.rising_min_growth_pct:
        reasons.append(f"Positive growth rate {growth:.1f}%.")
        return TrendClassificationResult(classification="Rising", confidence=conf, reasons=reasons)

    # 5. Declining
    if ts.span_days >= 170 and growth <= cfg.declining_max_growth_pct:
        reasons.append(f"Sustained negative growth {growth:.1f}%.")
        return TrendClassificationResult(
            classification="Declining", confidence=conf, reasons=reasons
        )

    # 6. Evergreen (>= 12m verified)
    if (
        ts.span_days >= 330
        and ts.median > cfg.baseline_epsilon
        and cv <= cfg.evergreen_max_cv
        and seasonality.seasonal_strength < cfg.evergreen_max_seasonal_strength
    ):
        reasons.append(
            f"Stable non-zero demand (CV={cv:.2f}, F_S={seasonality.seasonal_strength:.2f})."
        )
        return TrendClassificationResult(
            classification="Evergreen", confidence=conf, reasons=reasons
        )

    # 7. Volatile
    if cv > cfg.volatile_min_cv:
        reasons.append(f"High dispersion (CV={cv:.2f}) without consistent trend or seasonality.")
        return TrendClassificationResult(
            classification="Volatile", confidence=conf, reasons=reasons
        )

    reasons.append("Flat demand with < 12 months history; cannot be classified as Evergreen.")
    return TrendClassificationResult(classification="Stable", confidence=conf, reasons=reasons)
