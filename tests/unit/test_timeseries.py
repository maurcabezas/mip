"""Unit tests for deterministic time-series analysis."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from mip.analytics.timeseries import (
    IncompatibleSeriesError,
    ObservationPoint,
    analyze_timeseries,
)


def _make_monthly(values: list[float], *, scale: str = "relative_index") -> list[ObservationPoint]:
    base = datetime(2024, 1, 1, tzinfo=UTC)
    return [
        ObservationPoint(
            observation_id=i + 1,
            observed_at=base + timedelta(days=30 * i),
            value=v,
            granularity="monthly",
            metric_scale=scale,
            provider_code="google_trends_csv",
        )
        for i, v in enumerate(values)
    ]


def test_timeseries_growth_and_relative_index_flag() -> None:
    pts = _make_monthly([10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0, 50.0, 55.0, 60.0, 65.0])
    m = analyze_timeseries(pts, window_code="12m")
    assert m.is_relative_index is True
    assert m.trend_direction == "up"
    assert m.growth_rate_pct is not None and m.growth_rate_pct > 50.0
    assert m.pct_change == pytest.approx(550.0)
    assert m.coverage_ratio == 1.0


def test_timeseries_zero_baseline_and_outliers() -> None:
    pts = _make_monthly([0.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 120.0])
    m = analyze_timeseries(pts, window_code="12m")
    assert m.baseline_near_zero is True
    assert m.pct_change is None
    assert m.outlier_count >= 1


def test_timeseries_rejects_mixed_scales_and_granularities() -> None:
    pts = _make_monthly([10.0, 20.0])
    pts[1] = pts[1].model_copy(update={"metric_scale": "absolute_count"})
    with pytest.raises(IncompatibleSeriesError, match="metric scales"):
        analyze_timeseries(pts)

    pts2 = _make_monthly([10.0, 20.0])
    pts2[1] = pts2[1].model_copy(update={"granularity": "daily"})
    with pytest.raises(IncompatibleSeriesError, match="granularities"):
        analyze_timeseries(pts2)


def test_timeseries_window_slicing_produces_distinct_metrics() -> None:
    # 24 monthly points: flat 10.0 for first 20 months, sharp rise in last 4 months
    vals = [10.0] * 20 + [20.0, 40.0, 60.0, 80.0]
    pts = _make_monthly(vals)
    m_90d = analyze_timeseries(pts, window_code="90d")
    m_24m = analyze_timeseries(pts, window_code="24m")
    assert m_90d.point_count < m_24m.point_count
    assert m_90d.median > m_24m.median
    assert m_90d.absolute_change != m_24m.absolute_change


def test_compute_moving_average_series_monthly_windows_and_outliers() -> None:
    from mip.analytics.timeseries import compute_moving_average_series

    assert compute_moving_average_series([], granularity="monthly") == []

    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0, 110.0, 120.0]
    series = compute_moving_average_series(values, granularity="monthly")
    assert len(series) == 12
    assert series[0].sma_short is None
    assert series[1].sma_short is None
    assert series[2].sma_short == 20.0
    assert series[10].sma_long is None
    assert series[11].sma_long == 65.0
    assert series[0].ema == 10.0
    assert series[1].ema == 15.0  # alpha = 2/(3+1) = 0.5 -> 0.5*20 + 0.5*10 = 15.0

    spike_series = compute_moving_average_series(
        [10.0, 11.0, 10.0, 11.0, 10.0, 100.0], granularity="monthly"
    )
    assert spike_series[-1].is_outlier is True
    assert spike_series[0].is_outlier is False
