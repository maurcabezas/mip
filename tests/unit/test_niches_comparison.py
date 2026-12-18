"""Unit tests for Phase 6.2.1 pure deterministic Niche Comparison domain."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from mip.niches import (
    COMPARISON_VERSION,
    NicheCandidateResult,
    NicheComparisonInput,
    NicheMemberTopic,
    NicheScoringConfig,
    compare_niches,
)


def _cand(
    slug: str,
    *,
    market: str = "US",
    provider: str = "sample_seed",
    scale: str = "relative_index",
    score: float | None = 78.0,
    confidence: str = "HIGH",
    is_synth: bool = True,
    members: list[NicheMemberTopic] | None = None,
) -> NicheCandidateResult:
    return NicheCandidateResult(
        slug=slug,
        title=slug,
        market_code=market,
        provider_code=provider,
        metric_name="interest_index",
        metric_scale=scale,
        granularity="monthly",
        dominant_classification="Emerging",
        niche_score=score,
        confidence=confidence,
        breadth_count=len(members) if members else 1,
        coverage_ratio=0.95,
        contains_synthetic_data=is_synth,
        contains_real_data=not is_synth,
        data_origin="synthetic_only" if is_synth else "real_only",
        missing_dimensions=["competition"],
        members=members
        or [
            NicheMemberTopic(
                topic_id=uuid.uuid4(),
                slug=f"{slug}-t1",
                title=f"{slug} t1",
                role="core",
                weight=1.0,
            )
        ],
    )


def test_compare_niches_comparable_and_deterministic() -> None:
    shared_id = uuid.uuid4()
    m_shared = NicheMemberTopic(
        topic_id=shared_id, slug="botanical", title="botanical", role="core", weight=1.0
    )
    a = NicheComparisonInput(
        candidate=_cand("niche-a", score=82.0, members=[m_shared]),
        growth_rate_pct=15.0,
        volatility_cv=0.1,
        seasonal_strength=0.2,
    )
    b = NicheComparisonInput(
        candidate=_cand("niche-b", score=70.0, members=[m_shared]),
        growth_rate_pct=8.0,
        volatility_cv=0.15,
        seasonal_strength=0.3,
    )
    res1 = compare_niches([b, a])
    res2 = compare_niches([a, b])
    assert res1 == res2
    assert res1.comparison_version == COMPARISON_VERSION
    assert res1.compatibility.status == "comparable"
    assert res1.confidence == "HIGH"
    assert res1.dimensions[0].winner_slug == "niche-a"
    assert res1.similarities[0].topic_jaccard == 1.0
    assert res1.similarities[0].shared_topic_slugs == ["botanical"]


def test_compare_niches_partially_comparable_and_not_comparable() -> None:
    a = NicheComparisonInput(candidate=_cand("niche-us", market="US", is_synth=True))
    b = NicheComparisonInput(candidate=_cand("niche-gb", market="GB", is_synth=False))
    partial = compare_niches([a, b])
    assert partial.compatibility.status == "partially_comparable"
    assert partial.data_origin == "mixed"
    assert partial.confidence == "MEDIUM"  # downgraded from HIGH
    assert partial.dimensions[0].winner_slug is None

    c_wiki = NicheComparisonInput(
        candidate=_cand("niche-wiki", provider="wikimedia", scale="absolute_count", is_synth=False)
    )
    incompat = compare_niches([a, c_wiki])
    assert incompat.compatibility.status == "not_comparable"
    assert incompat.confidence == "INSUFFICIENT"
    assert incompat.dimensions[0].comparable is False


def test_compare_niches_missing_score_and_incompatible_config_and_dates() -> None:
    a = NicheComparisonInput(
        candidate=_cand("a", score=None, confidence="INSUFFICIENT"),
        analysis_start=datetime(2026, 1, 1, tzinfo=UTC),
        analysis_end=datetime(2026, 6, 1, tzinfo=UTC),
    )
    b = NicheComparisonInput(
        candidate=_cand("b", score=80.0),
        scoring_config=NicheScoringConfig(
            weight_opportunity=0.5, weight_breadth=0.25, weight_coverage=0.25
        ),
        analysis_start=datetime(2024, 1, 1, tzinfo=UTC),
        analysis_end=datetime(2024, 6, 1, tzinfo=UTC),
    )
    res = compare_niches([a, b])
    assert res.compatibility.status == "partially_comparable"
    assert res.compatibility.scoring_compatible is False
    assert res.compatibility.temporal_compatible is False
    assert res.dimensions[0].values_by_slug["a"] is None
    assert res.confidence == "INSUFFICIENT"

    with pytest.raises(ValueError, match="At least two niches"):
        compare_niches([a])


def test_compare_niches_partial_overlap_and_tie_handling() -> None:
    a = NicheComparisonInput(
        candidate=_cand("niche-a", score=80.0),
        analysis_start=datetime(2025, 1, 1, tzinfo=UTC),
        analysis_end=datetime(2025, 12, 31, tzinfo=UTC),
    )
    b = NicheComparisonInput(
        candidate=_cand("niche-b", score=80.0),
        analysis_start=datetime(2025, 6, 1, tzinfo=UTC),
        analysis_end=datetime(2026, 5, 31, tzinfo=UTC),
    )
    partial_overlap = compare_niches([a, b])
    assert partial_overlap.compatibility.status == "partially_comparable"
    assert partial_overlap.compatibility.temporal_compatible is False
    assert "partially overlap" in " ".join(partial_overlap.compatibility.reasons).lower()

    tied = compare_niches(
        [
            NicheComparisonInput(candidate=_cand("niche-a", score=80.0)),
            NicheComparisonInput(candidate=_cand("niche-b", score=80.0)),
        ]
    )
    assert tied.compatibility.status == "comparable"
    assert tied.dimensions[0].winner_slug is None
    assert tied.dimensions[0].note == "Tied niche_score; no single winner."


def test_compare_niches_metric_granularity_provider_window_and_validation() -> None:
    base = NicheComparisonInput(candidate=_cand("base", provider="g_trends"))
    diff_metric = NicheComparisonInput(
        candidate=_cand("diff-metric", provider="g_trends").model_copy(
            update={"metric_name": "pageviews"}
        )
    )
    diff_gran = NicheComparisonInput(
        candidate=_cand("diff-gran", provider="g_trends").model_copy(
            update={"granularity": "weekly"}
        )
    )
    assert compare_niches([base, diff_metric]).compatibility.status == "not_comparable"
    assert compare_niches([base, diff_gran]).compatibility.status == "not_comparable"

    diff_prov = NicheComparisonInput(candidate=_cand("diff-prov", provider="wikimedia"))
    res_prov = compare_niches([base, diff_prov])
    assert res_prov.compatibility.status == "partially_comparable"

    diff_win = NicheComparisonInput(
        candidate=_cand("diff-win", provider="g_trends"), window_code="12m"
    )
    res_win = compare_niches([base, diff_win])
    assert res_win.compatibility.status == "partially_comparable"
    assert res_win.compatibility.temporal_compatible is False

    with pytest.raises(ValueError, match="Duplicate niche slugs"):
        compare_niches([base, base])

    with pytest.raises(ValueError, match="At least two niches"):
        compare_niches([])

    with pytest.raises(ValueError, match="analysis_start must be <= analysis_end"):
        NicheComparisonInput(
            candidate=_cand("bad-dates"),
            analysis_start=datetime(2026, 6, 1, tzinfo=UTC),
            analysis_end=datetime(2026, 1, 1, tzinfo=UTC),
        )

    with pytest.raises(ValueError, match="growth_rate_pct must be finite"):
        NicheComparisonInput(candidate=_cand("nan-val"), growth_rate_pct=float("nan"))
