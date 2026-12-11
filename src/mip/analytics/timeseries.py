"""Deterministic time-series analysis over normalised UTC observations."""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from mip.analytics.config import AnalyticsThresholds

_GRANULARITY_DAYS = {"daily": 1.0, "weekly": 7.0, "monthly": 30.4375}
WINDOW_DAYS: dict[str, int] = {
    "30d": 30,
    "90d": 90,
    "6m": 182,
    "12m": 365,
    "24m": 730,
    "5y": 1825,
}


class IncompatibleSeriesError(ValueError):
    """Raised when incompatible metric scales or granularities are combined."""


class ObservationPoint(BaseModel):
    """Single normalised observation point passed into pure analytics functions."""

    observation_id: int
    observed_at: datetime
    value: float
    granularity: Literal["daily", "weekly", "monthly"]
    metric_scale: str
    provider_code: str = "unknown"


class TimeSeriesMetrics(BaseModel):
    """Deterministic statistical summary for a homogeneous observation series."""

    window_code: str
    granularity: Literal["daily", "weekly", "monthly"] | None = None
    metric_scale: str | None = None
    is_relative_index: bool = False
    point_count: int = 0
    expected_points: int = 0
    missing_points: int = 0
    coverage_ratio: float = 0.0
    span_days: float = 0.0
    median: float = 0.0
    mean: float = 0.0
    std_dev: float = 0.0
    volatility_cv: float | None = None
    absolute_change: float = 0.0
    pct_change: float | None = None
    baseline_near_zero: bool = False
    growth_rate_pct: float | None = None
    sma_short: float | None = None
    sma_long: float | None = None
    ema: float | None = None
    momentum: float = 0.0
    yoy_delta_pct: float | None = None
    outlier_count: int = 0
    max_mad_zscore: float = 0.0
    trend_direction: Literal["up", "down", "flat", "insufficient"] = "insufficient"
    trend_strength: float = 0.0
    evidence_observation_ids: list[int] = Field(default_factory=list)


class MovingAveragePoint(BaseModel):
    """Per-point moving-average and outlier overlay values."""

    sma_short: float | None = None
    sma_long: float | None = None
    ema: float
    is_outlier: bool = False


def moving_average_windows(
    granularity: Literal["daily", "weekly", "monthly"],
) -> tuple[int, int]:
    """Return (sma_short_window, sma_long_window) for the given granularity."""
    if granularity == "monthly":
        return (3, 12)
    return (7, 30)


def compute_moving_average_series(
    values: list[float],
    *,
    granularity: Literal["daily", "weekly", "monthly"],
    thresholds: AnalyticsThresholds | None = None,
) -> list[MovingAveragePoint]:
    """Compute per-point SMA, EMA, and outlier flags matching analyze_timeseries()."""
    if not values:
        return []
    cfg = thresholds or AnalyticsThresholds()
    short_win, long_win = moving_average_windows(granularity)
    alpha = 2.0 / (short_win + 1.0)

    median_val = float(statistics.median(values))
    abs_devs = [abs(v - median_val) for v in values]
    mad = float(statistics.median(abs_devs))
    mean_ad = float(statistics.fmean(abs_devs)) if abs_devs else 0.0

    results: list[MovingAveragePoint] = []
    ema_current = values[0]
    for i, val in enumerate(values):
        if i > 0:
            ema_current = alpha * val + (1.0 - alpha) * ema_current
        sma_s = (
            round(float(statistics.fmean(values[i - short_win + 1 : i + 1])), 4)
            if i + 1 >= short_win
            else None
        )
        sma_l = (
            round(float(statistics.fmean(values[i - long_win + 1 : i + 1])), 4)
            if i + 1 >= long_win
            else None
        )
        dev = abs_devs[i]
        if mad > cfg.baseline_epsilon:
            z = 0.6745 * dev / mad
        elif mean_ad > cfg.baseline_epsilon:
            z = dev / (1.253314 * mean_ad)
        else:
            z = 0.0
        results.append(
            MovingAveragePoint(
                sma_short=sma_s,
                sma_long=sma_l,
                ema=round(ema_current, 4),
                is_outlier=(z >= cfg.anomaly_mad_zscore),
            )
        )
    return results


def _theil_sen_slope(values: list[float]) -> float:
    """Compute robust Theil-Sen median pairwise slope."""
    n = len(values)
    if n < 2:
        return 0.0
    slopes: list[float] = []
    for i in range(n):
        for j in range(i + 1, n):
            slopes.append((values[j] - values[i]) / float(j - i))
    return float(statistics.median(slopes)) if slopes else 0.0


def _ema(values: list[float], span: int) -> float:
    alpha = 2.0 / (span + 1.0)
    current = values[0]
    for v in values[1:]:
        current = alpha * v + (1.0 - alpha) * current
    return current


def slice_points_to_window(
    points: list[ObservationPoint],
    window_code: str,
) -> list[ObservationPoint]:
    """Slice observations to the lookback window anchored at the latest observed_at."""
    if window_code not in WINDOW_DAYS:
        raise ValueError(f"Unsupported window_code: {window_code!r}")
    if not points:
        return []
    latest = max(p.observed_at for p in points)
    cutoff = latest - timedelta(days=WINDOW_DAYS[window_code])
    return [p for p in points if p.observed_at >= cutoff]


def analyze_timeseries(
    points: list[ObservationPoint],
    *,
    window_code: str = "12m",
    thresholds: AnalyticsThresholds | None = None,
) -> TimeSeriesMetrics:
    """Compute deterministic time-series indicators without mutating inputs."""
    cfg = thresholds or AnalyticsThresholds()
    windowed = slice_points_to_window(points, window_code)
    if not windowed:
        return TimeSeriesMetrics(window_code=window_code)

    scales = {p.metric_scale for p in windowed}
    if len(scales) > 1:
        raise IncompatibleSeriesError(f"Cannot combine mixed metric scales: {sorted(scales)}")
    granularities = {p.granularity for p in windowed}
    if len(granularities) > 1:
        raise IncompatibleSeriesError(
            f"Cannot combine mixed granularities: {sorted(granularities)}"
        )

    granularity = windowed[0].granularity
    metric_scale = windowed[0].metric_scale
    ordered = sorted(windowed, key=lambda p: p.observed_at)
    values = [p.value for p in ordered]
    n = len(values)

    span_days = max(
        0.0, (ordered[-1].observed_at - ordered[0].observed_at).total_seconds() / 86400.0
    )
    step_days = _GRANULARITY_DAYS[granularity]
    expected_points = max(n, int(round(span_days / step_days)) + 1)
    missing_points = max(0, expected_points - n)
    coverage_ratio = min(1.0, n / expected_points) if expected_points > 0 else 0.0

    median_val = float(statistics.median(values))
    mean_val = float(statistics.fmean(values))
    std_val = float(statistics.pstdev(values)) if n > 1 else 0.0
    volatility_cv = (std_val / mean_val) if abs(mean_val) >= cfg.baseline_epsilon else None

    first_val = values[0]
    last_val = values[-1]
    abs_change = last_val - first_val
    baseline_near_zero = abs(first_val) < cfg.baseline_epsilon
    pct_change = None if baseline_near_zero else (abs_change / abs(first_val)) * 100.0

    slope = _theil_sen_slope(values)
    denom = max(abs(median_val), abs(mean_val))
    growth_rate_pct = (
        None if denom < cfg.baseline_epsilon else (slope * max(1, n - 1) / denom) * 100.0
    )

    short_win = min(n, 3 if granularity == "monthly" else 7)
    long_win = min(n, 12 if granularity == "monthly" else 30)
    sma_short = float(statistics.fmean(values[-short_win:]))
    sma_long = float(statistics.fmean(values[-long_win:]))
    ema_val = _ema(values, span=short_win)

    mid = n // 2
    if mid >= 2 and (n - mid) >= 2:
        prior_slope = _theil_sen_slope(values[:mid])
        recent_slope = _theil_sen_slope(values[mid:])
        momentum = recent_slope - prior_slope
    else:
        momentum = 0.0

    yoy_delta_pct: float | None = None
    cycle_steps = {"daily": 365, "weekly": 52, "monthly": 12}[granularity]
    if n > cycle_steps and abs(values[-1 - cycle_steps]) >= cfg.baseline_epsilon:
        prev_yoy = values[-1 - cycle_steps]
        yoy_delta_pct = ((last_val - prev_yoy) / abs(prev_yoy)) * 100.0

    abs_devs = [abs(v - median_val) for v in values]
    mad = float(statistics.median(abs_devs))
    outlier_count = 0
    max_z = 0.0
    if mad > cfg.baseline_epsilon:
        for dev in abs_devs:
            z = 0.6745 * dev / mad
            if z > max_z:
                max_z = z
            if z >= cfg.anomaly_mad_zscore:
                outlier_count += 1
    else:
        mean_ad = float(statistics.fmean(abs_devs)) if abs_devs else 0.0
        if mean_ad > cfg.baseline_epsilon:
            for dev in abs_devs:
                z = dev / (1.253314 * mean_ad)
                if z > max_z:
                    max_z = z
                if z >= cfg.anomaly_mad_zscore:
                    outlier_count += 1

    if (
        n < cfg.min_points
        or coverage_ratio < cfg.min_coverage_ratio
        or all(abs(v) < cfg.baseline_epsilon for v in values)
    ):
        direction: Literal["up", "down", "flat", "insufficient"] = "insufficient"
        strength = 0.0
    else:
        gr = growth_rate_pct or 0.0
        if gr >= cfg.rising_min_growth_pct:
            direction = "up"
        elif gr <= -cfg.rising_min_growth_pct:
            direction = "down"
        else:
            direction = "flat"
        strength = min(1.0, abs(gr) / 50.0) if not math.isnan(gr) else 0.0

    return TimeSeriesMetrics(
        window_code=window_code,
        granularity=granularity,
        metric_scale=metric_scale,
        is_relative_index=(metric_scale == "relative_index"),
        point_count=n,
        expected_points=expected_points,
        missing_points=missing_points,
        coverage_ratio=round(coverage_ratio, 4),
        span_days=round(span_days, 2),
        median=round(median_val, 4),
        mean=round(mean_val, 4),
        std_dev=round(std_val, 4),
        volatility_cv=round(volatility_cv, 4) if volatility_cv is not None else None,
        absolute_change=round(abs_change, 4),
        pct_change=round(pct_change, 4) if pct_change is not None else None,
        baseline_near_zero=baseline_near_zero,
        growth_rate_pct=round(growth_rate_pct, 4) if growth_rate_pct is not None else None,
        sma_short=round(sma_short, 4),
        sma_long=round(sma_long, 4),
        ema=round(ema_val, 4),
        momentum=round(momentum, 4),
        yoy_delta_pct=round(yoy_delta_pct, 4) if yoy_delta_pct is not None else None,
        outlier_count=outlier_count,
        max_mad_zscore=round(max_z, 4),
        trend_direction=direction,
        trend_strength=round(strength, 4),
        evidence_observation_ids=[p.observation_id for p in ordered],
    )
