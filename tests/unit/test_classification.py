"""Unit tests for deterministic topic trend classification."""

from __future__ import annotations

from mip.analytics.classification import classify_topic
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.timeseries import TimeSeriesMetrics


def test_classification_priority_and_insufficient_data() -> None:
    insufficient_ts = TimeSeriesMetrics(window_code="12m", point_count=4, coverage_ratio=0.4)
    res = classify_topic(insufficient_ts, SeasonalityResult())
    assert res.classification == "Unclassified"
    assert res.confidence == "INSUFFICIENT"

    seasonal_ts = TimeSeriesMetrics(
        window_code="24m",
        point_count=24,
        coverage_ratio=1.0,
        span_days=720.0,
        trend_direction="flat",
        growth_rate_pct=2.0,
        volatility_cv=0.4,
    )
    s_res = classify_topic(
        seasonal_ts,
        SeasonalityResult(is_seasonal=True, seasonal_strength=0.85, confidence="HIGH"),
        provider_count=2,
    )
    assert s_res.classification == "Seasonal"
    assert s_res.confidence == "HIGH"


def test_classification_emerging_declining_and_evergreen() -> None:
    emerging_ts = TimeSeriesMetrics(
        window_code="90d",
        point_count=12,
        coverage_ratio=1.0,
        span_days=90.0,
        trend_direction="up",
        growth_rate_pct=28.0,
        momentum=1.5,
        volatility_cv=0.2,
    )
    assert classify_topic(emerging_ts, SeasonalityResult()).classification == "Emerging"

    declining_ts = TimeSeriesMetrics(
        window_code="12m",
        point_count=12,
        coverage_ratio=1.0,
        span_days=330.0,
        trend_direction="down",
        growth_rate_pct=-25.0,
        volatility_cv=0.2,
    )
    assert classify_topic(declining_ts, SeasonalityResult()).classification == "Declining"

    evergreen_ts = TimeSeriesMetrics(
        window_code="12m",
        point_count=12,
        coverage_ratio=1.0,
        span_days=340.0,
        median=60.0,
        trend_direction="flat",
        growth_rate_pct=1.0,
        volatility_cv=0.15,
    )
    assert classify_topic(evergreen_ts, SeasonalityResult()).classification == "Evergreen"


def test_classification_stable_rising_event_driven_and_volatile() -> None:
    # Short-history (< 12m) flat topic must be Stable, never Evergreen
    short_flat = TimeSeriesMetrics(
        window_code="90d",
        point_count=12,
        coverage_ratio=1.0,
        span_days=90.0,
        median=40.0,
        trend_direction="flat",
        growth_rate_pct=1.0,
        volatility_cv=0.15,
    )
    assert classify_topic(short_flat, SeasonalityResult()).classification == "Stable"

    rising_ts = TimeSeriesMetrics(
        window_code="6m",
        point_count=20,
        coverage_ratio=1.0,
        span_days=180.0,
        trend_direction="up",
        growth_rate_pct=8.0,
        volatility_cv=0.2,
    )
    assert classify_topic(rising_ts, SeasonalityResult()).classification == "Rising"

    event_ts = TimeSeriesMetrics(
        window_code="6m",
        point_count=20,
        coverage_ratio=1.0,
        span_days=180.0,
        trend_direction="flat",
        growth_rate_pct=2.0,
        outlier_count=1,
        max_mad_zscore=4.2,
        volatility_cv=0.3,
    )
    assert classify_topic(event_ts, SeasonalityResult()).classification == "Event-driven"

    volatile_ts = TimeSeriesMetrics(
        window_code="12m",
        point_count=20,
        coverage_ratio=1.0,
        span_days=340.0,
        median=0.0,
        trend_direction="flat",
        growth_rate_pct=1.0,
        volatility_cv=0.85,
    )
    assert classify_topic(volatile_ts, SeasonalityResult()).classification == "Volatile"
