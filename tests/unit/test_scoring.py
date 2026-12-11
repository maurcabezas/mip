"""Unit tests for explainable 0-100 market opportunity scoring."""

from __future__ import annotations

from mip.analytics.classification import TrendClassificationResult
from mip.analytics.scoring import OpportunityInputs, compute_opportunity_score
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.timeseries import TimeSeriesMetrics


def test_scoring_missing_competition_caps_confidence_and_renormalizes() -> None:
    ts = TimeSeriesMetrics(
        window_code="24m",
        point_count=24,
        coverage_ratio=1.0,
        span_days=720.0,
        median=75.0,
        is_relative_index=True,
        growth_rate_pct=20.0,
        volatility_cv=0.20,
        trend_direction="up",
        evidence_observation_ids=[1, 2, 3],
    )
    seasonality = SeasonalityResult(is_seasonal=False, seasonal_strength=0.2)
    cls = TrendClassificationResult(classification="Emerging", confidence="HIGH")

    score = compute_opportunity_score(
        ts,
        seasonality,
        cls,
        inputs=OpportunityInputs(provider_count=2, market_count=2, competition_score=None),
    )
    assert score.total_score is not None
    assert 0.0 <= score.total_score <= 100.0
    assert score.confidence == "MEDIUM"
    assert "competition" in score.missing_dimensions
    assert score.normalized_subscores["competition"] is None
    assert sum(score.effective_weights.values()) == pytest_approx(1.0)
    assert score.total_score == pytest_approx(sum(score.contributions.values()), abs_tol=0.05)


def test_scoring_withholds_score_when_insufficient() -> None:
    ts = TimeSeriesMetrics(window_code="12m", point_count=2, coverage_ratio=0.2)
    cls = TrendClassificationResult(
        classification="Unclassified",
        confidence="INSUFFICIENT",
        insufficient_data_reason="Too few points",
    )
    score = compute_opportunity_score(ts, SeasonalityResult(), cls)
    assert score.total_score is None
    assert score.confidence == "INSUFFICIENT"
    assert score.score_band == "insufficient"


def pytest_approx(expected: float, abs_tol: float = 1e-4) -> object:
    import pytest

    return pytest.approx(expected, abs=abs_tol)
