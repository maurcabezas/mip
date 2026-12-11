"""Unit tests for seasonality analysis and >=24-month guardrail."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from mip.analytics.seasonality import analyze_seasonality
from mip.analytics.timeseries import ObservationPoint


def _monthly_series(months: int, *, amplitude: float = 40.0) -> list[ObservationPoint]:
    pts: list[ObservationPoint] = []
    for i in range(months):
        year = 2023 + (i // 12)
        month = (i % 12) + 1
        # Peak consistently in month 11 (November)
        val = 50.0 + amplitude * math.cos(2 * math.pi * (month - 11) / 12.0)
        pts.append(
            ObservationPoint(
                observation_id=i + 1,
                observed_at=datetime(year, month, 1, tzinfo=UTC),
                value=val,
                granularity="monthly",
                metric_scale="relative_index",
            )
        )
    return pts


def test_seasonality_rejects_single_year_spike() -> None:
    pts = _monthly_series(12, amplitude=45.0)
    res = analyze_seasonality(pts, coverage_ratio=1.0)
    assert res.is_seasonal is False
    assert res.confidence == "INSUFFICIENT"
    assert res.single_cycle_candidate is True


def test_seasonality_detects_two_complete_cycles() -> None:
    pts = _monthly_series(24, amplitude=40.0)
    res = analyze_seasonality(pts, coverage_ratio=1.0)
    assert res.is_seasonal is True
    assert res.period == "annual_12m"
    assert res.cycles_observed == 2
    assert 11 in res.peak_months
    assert res.seasonal_strength >= 0.60
    assert res.confidence == "HIGH"


def test_seasonality_rejects_low_coverage() -> None:
    pts = _monthly_series(24, amplitude=40.0)
    res = analyze_seasonality(pts, coverage_ratio=0.50)
    assert res.is_seasonal is False
    assert res.confidence == "INSUFFICIENT"
