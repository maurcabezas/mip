"""Unit tests for Phase 6.5.1 pure deterministic Opportunity Ranking domain."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from mip.opportunities import (
    OPPORTUNITY_RANKING_VERSION,
    OpportunityInput,
    OpportunitySignalInput,
    RankingWeightsConfig,
    compute_ranking_config_hash,
    rank_opportunities,
)
from mip.signals.models import SeriesIdentity

_T1 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
_T2 = _T1 + timedelta(days=7)
_GEN = datetime(2026, 12, 26, 13, 0, tzinfo=UTC)
_SERIES = SeriesIdentity(
    provider_code="sample_seed",
    market_code="US",
    metric_name="interest_index",
    metric_scale="relative_index",
    granularity="monthly",
)


def _sig(
    sig_id: str,
    sig_type: str = "emerging",
    state: str = "active",
    conf: str = "HIGH",
    at: datetime = _T1,
) -> OpportunitySignalInput:
    return OpportunitySignalInput(
        signal_id=sig_id,
        series_identity=_SERIES,
        signal_type=sig_type,
        lifecycle_state=state,
        confidence=conf,
        first_detected_at=at,
    )


def test_weights_validation_and_config_hash() -> None:
    cfg = RankingWeightsConfig()
    assert compute_ranking_config_hash(cfg) == compute_ranking_config_hash(RankingWeightsConfig())
    with pytest.raises(ValidationError, match="sum to 1.0"):
        RankingWeightsConfig(niche_quality=0.5, signal_strength=0.5)


def test_signal_deduplication_uses_latest_and_excludes_terminal() -> None:
    item = OpportunityInput(
        niche_id="n1",
        niche_slug="alpha",
        title="Alpha",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=0.95,
        signals=[
            _sig("s1", "emerging", "strengthening", "HIGH", _T1),
            _sig("s2", "emerging", "weakening", "LOW", _T2),  # latest wins!
            _sig("s3", "declining", "resolved", "HIGH", _T2),  # terminal ignored
            _sig("s4", "seasonal_context", "active", "HIGH", _T2),  # neutral 0.0
        ],
        landscape_market_code="US",
        landscape_confidence="HIGH",
        landscape_competitor_count=5,
        contains_real_data=True,
    )
    res = rank_opportunities([item], generated_at=_GEN)
    assert res.ranking_version == OPPORTUNITY_RANKING_VERSION
    opp = res.opportunities[0]
    assert opp.confidence == "HIGH"
    sig_dim = next(d for d in opp.dimensions if d.dimension == "signal_strength")
    # Latest emerging: 25.0 * 0.60 * 0.50 = 7.5 -> 50.0 + 7.5 = 57.5
    assert sig_dim.raw_score == 57.5


def test_synthetic_confidence_cap_and_competitive_compatibility() -> None:
    synth = OpportunityInput(
        niche_id="s1",
        niche_slug="synth",
        title="Synth",
        market_code="US",
        niche_score=90.0,
        coverage_ratio=1.0,
        landscape_market_code="US",
        landscape_confidence="HIGH",
        landscape_competitor_count=2,
        contains_synthetic_data=True,
    )
    mismatch = OpportunityInput(
        niche_id="m1",
        niche_slug="mismatch",
        title="Mismatch",
        market_code="US",
        niche_score=70.0,
        coverage_ratio=0.9,
        landscape_market_code="GB",
        landscape_confidence="HIGH",
        landscape_competitor_count=2,
        contains_real_data=True,
    )
    zero_comp = OpportunityInput(
        niche_id="z1",
        niche_slug="zero",
        title="Zero",
        market_code="US",
        niche_score=70.0,
        coverage_ratio=0.9,
        landscape_market_code="US",
        landscape_confidence="HIGH",
        landscape_competitor_count=0,
        contains_real_data=True,
    )
    res = rank_opportunities([synth, mismatch, zero_comp], generated_at=_GEN)
    by_slug = {o.niche_slug: o for o in res.opportunities}
    assert by_slug["synth"].confidence == "LOW"
    assert "competitive_context" in by_slug["mismatch"].missing_dimensions
    assert "competitive_context" in by_slug["zero"].missing_dimensions


def test_insufficient_weight_and_sensitivity_and_order_independence() -> None:
    a = OpportunityInput(
        niche_id="a",
        niche_slug="a",
        title="A",
        market_code="US",
        niche_score=90.0,
        coverage_ratio=0.9,
        signals=[_sig("sa", "declining", "active", "HIGH", _T1)],
        contains_real_data=True,
    )
    b = OpportunityInput(
        niche_id="b",
        niche_slug="b",
        title="B",
        market_code="US",
        niche_score=60.0,
        coverage_ratio=0.9,
        signals=[_sig("sb", "emerging", "strengthening", "HIGH", _T1)],
        contains_real_data=True,
    )
    sparse = OpportunityInput(
        niche_id="c",
        niche_slug="c",
        title="C",
        market_code="US",
        niche_score=None,
        coverage_ratio=None,
        contains_real_data=True,
    )
    r_niche = rank_opportunities(
        [a, b, sparse],
        generated_at=_GEN,
        config=RankingWeightsConfig(
            niche_quality=0.60, signal_strength=0.15, data_coverage=0.15, competitive_context=0.10
        ),
    )
    r_sig = rank_opportunities(
        [a, b, sparse],
        generated_at=_GEN,
        config=RankingWeightsConfig(
            niche_quality=0.15, signal_strength=0.60, data_coverage=0.15, competitive_context=0.10
        ),
    )
    assert r_niche.opportunities[0].niche_slug == "a"
    assert r_sig.opportunities[0].niche_slug == "b"
    assert r_niche.opportunities[-1].niche_slug == "c"
    assert r_niche.opportunities[-1].composite_score is None
    assert r_niche.opportunities[-1].confidence == "INSUFFICIENT"

    r_rev = rank_opportunities(
        [sparse, b, a],
        generated_at=_GEN,
        config=RankingWeightsConfig(
            niche_quality=0.60, signal_strength=0.15, data_coverage=0.15, competitive_context=0.10
        ),
    )
    assert r_niche == r_rev


def test_default_weights_bounds_and_distinct_config_hashes() -> None:
    cfg = RankingWeightsConfig()
    assert (cfg.niche_quality, cfg.signal_strength, cfg.data_coverage, cfg.competitive_context) == (
        0.35,
        0.30,
        0.20,
        0.15,
    )
    alt = RankingWeightsConfig(
        niche_quality=0.40, signal_strength=0.25, data_coverage=0.20, competitive_context=0.15
    )
    assert compute_ranking_config_hash(cfg) != compute_ranking_config_hash(alt)
    with pytest.raises(ValidationError):
        RankingWeightsConfig(
            niche_quality=0.0, signal_strength=0.5, data_coverage=0.3, competitive_context=0.2
        )
    with pytest.raises(ValidationError):
        RankingWeightsConfig(
            niche_quality=1.1, signal_strength=0.1, data_coverage=0.1, competitive_context=0.1
        )


def test_provenance_unknown_and_mixed_origins() -> None:
    unknown = OpportunityInput(
        niche_id="u1",
        niche_slug="unknown",
        title="Unknown",
        market_code="US",
        niche_score=90.0,
        coverage_ratio=1.0,
        landscape_market_code="US",
        landscape_confidence="HIGH",
        landscape_competitor_count=2,
        contains_synthetic_data=False,
        contains_real_data=False,
    )
    mixed = OpportunityInput(
        niche_id="m1",
        niche_slug="mixed",
        title="Mixed",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=0.9,
        signals=[_sig("sm", "emerging", "active", "HIGH", _T1)],
        contains_synthetic_data=True,
        contains_real_data=True,
    )
    real = OpportunityInput(
        niche_id="r1",
        niche_slug="real",
        title="Real",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=0.9,
        contains_real_data=True,
    )
    res_unknown = rank_opportunities([unknown], generated_at=_GEN)
    opp_u = res_unknown.opportunities[0]
    assert opp_u.data_origin == "unknown"
    assert res_unknown.data_origin == "unknown"
    assert opp_u.confidence == "LOW"
    assert any("origin unknown" in lim.lower() for lim in opp_u.limitations)

    res_mixed = rank_opportunities([mixed, real], generated_at=_GEN)
    assert res_mixed.data_origin == "mixed"
    by_slug = {o.niche_slug: o for o in res_mixed.opportunities}
    assert by_slug["mixed"].data_origin == "mixed"
    assert by_slug["mixed"].confidence == "MEDIUM"
    assert by_slug["real"].data_origin == "real_only"


def test_signal_multipliers_clamping_expired_insufficient_and_tie_break() -> None:
    s1 = _sig("s1", "accelerating", "new", "MEDIUM", _T1)  # 15 * 0.85 * 0.75 = 9.5625
    s2 = _sig("s2", "decelerating", "active", "HIGH", _T1)  # -15 * 1.0 * 1.0 = -15.0
    s3 = _sig("s3", "anomalous", "active", "HIGH", _T1)  # 0.0
    s4 = _sig("s4", "declining", "expired", "HIGH", _T2)  # excluded
    s5 = _sig("s5", "emerging", "active", "INSUFFICIENT", _T2)  # excluded
    # Same-timestamp tie-break for emerging: signal_id "z_win" > "a_lose"
    s6_lose = _sig("a_lose", "emerging", "weakening", "LOW", _T1)
    s6_win = _sig("z_win", "emerging", "active", "HIGH", _T1)  # +25.0
    item = OpportunityInput(
        niche_id="n1",
        niche_slug="multi",
        title="Multi",
        market_code="US",
        niche_score=75.0,
        coverage_ratio=0.85,
        signals=[s1, s2, s3, s4, s5, s6_lose, s6_win],
        contains_real_data=True,
    )
    res = rank_opportunities([item], generated_at=_GEN)
    sig_dim = next(d for d in res.opportunities[0].dimensions if d.dimension == "signal_strength")
    assert sig_dim.raw_score == round(50.0 + (9.5625 - 15.0 + 25.0), 2)

    # Clamping above +50 using three distinct series
    other1 = _SERIES.model_copy(update={"metric_name": "m1"})
    other2 = _SERIES.model_copy(update={"metric_name": "m2"})
    clamped_item = OpportunityInput(
        niche_id="nc",
        niche_slug="clamped",
        title="Clamped",
        market_code="US",
        niche_score=75.0,
        coverage_ratio=0.85,
        signals=[
            _sig("c1", "emerging", "strengthening", "HIGH", _T1),
            OpportunitySignalInput(
                signal_id="c2",
                series_identity=other1,
                signal_type="emerging",
                lifecycle_state="strengthening",
                confidence="HIGH",
                first_detected_at=_T1,
            ),
            OpportunitySignalInput(
                signal_id="c3",
                series_identity=other2,
                signal_type="emerging",
                lifecycle_state="strengthening",
                confidence="HIGH",
                first_detected_at=_T1,
            ),
        ],
        contains_real_data=True,
    )
    res_clamped = rank_opportunities([clamped_item], generated_at=_GEN)
    c_dim = next(
        d for d in res_clamped.opportunities[0].dimensions if d.dimension == "signal_strength"
    )
    assert c_dim.raw_score == 100.0


def test_competitive_low_confidence_accepted_and_unavailable_cases() -> None:
    low_ok = OpportunityInput(
        niche_id="l1",
        niche_slug="low-ok",
        title="Low OK",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=0.9,
        landscape_market_code="us",
        landscape_confidence="LOW",
        landscape_competitor_count=4,
        contains_real_data=True,
    )
    no_count = low_ok.model_copy(
        update={"niche_id": "n2", "niche_slug": "no-count", "landscape_competitor_count": None}
    )
    no_conf = low_ok.model_copy(
        update={"niche_id": "n3", "niche_slug": "no-conf", "landscape_confidence": None}
    )
    ins_conf = low_ok.model_copy(
        update={"niche_id": "n4", "niche_slug": "ins-conf", "landscape_confidence": "INSUFFICIENT"}
    )
    no_mkt = low_ok.model_copy(
        update={"niche_id": "n5", "niche_slug": "no-mkt", "landscape_market_code": None}
    )
    res = rank_opportunities([low_ok, no_count, no_conf, ins_conf, no_mkt], generated_at=_GEN)
    by_slug = {o.niche_slug: o for o in res.opportunities}
    assert "competitive_context" not in by_slug["low-ok"].missing_dimensions
    for slug in ("no-count", "no-conf", "ins-conf", "no-mkt"):
        assert "competitive_context" in by_slug[slug].missing_dimensions


def test_renormalisation_threshold_confidence_tree_and_slug_tie_break() -> None:
    cfg_49 = RankingWeightsConfig(
        niche_quality=0.49, signal_strength=0.20, data_coverage=0.20, competitive_context=0.11
    )
    cfg_50 = RankingWeightsConfig(
        niche_quality=0.50, signal_strength=0.20, data_coverage=0.20, competitive_context=0.10
    )
    # Only niche_quality available: avail_weight 0.49 -> None, 0.50 -> scored (re-normalised to 1.0)
    only_niche_no_cov = OpportunityInput(
        niche_id="t1",
        niche_slug="beta",
        title="Beta",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=None,
        contains_real_data=True,
    )
    r49 = rank_opportunities([only_niche_no_cov], generated_at=_GEN, config=cfg_49)
    assert r49.opportunities[0].available_weight == 0.49
    assert r49.opportunities[0].composite_score is None
    assert r49.opportunities[0].confidence == "INSUFFICIENT"

    r50 = rank_opportunities([only_niche_no_cov], generated_at=_GEN, config=cfg_50)
    opp50 = r50.opportunities[0]
    assert opp50.available_weight == 0.50
    assert opp50.composite_score == 80.0
    assert opp50.confidence == "INSUFFICIENT"  # coverage_ratio is None
    n_dim = next(d for d in opp50.dimensions if d.dimension == "niche_quality")
    assert n_dim.effective_weight == 1.0
    assert n_dim.weighted_contribution == 80.0

    # Fallback LOW branch: real_only, coverage_ratio=0.70, avail_weight=0.69 (< 0.75)
    low_fallback = only_niche_no_cov.model_copy(update={"coverage_ratio": 0.70})
    r_low = rank_opportunities([low_fallback], generated_at=_GEN, config=cfg_49)
    assert r_low.opportunities[0].confidence == "LOW"
    assert r_low.opportunities[0].available_weight == 0.69

    # Equal-score slug tie-breaking: "alpha" before "beta"
    alpha_tie = only_niche_no_cov.model_copy(update={"niche_id": "t2", "niche_slug": "alpha"})
    r_tie = rank_opportunities([only_niche_no_cov, alpha_tie], generated_at=_GEN, config=cfg_50)
    assert [o.niche_slug for o in r_tie.opportunities] == ["alpha", "beta"]
    assert r_tie.opportunities[0].rank == 1
    assert r_tie.opportunities[1].rank == 2


def test_confidence_decision_tree_boundaries() -> None:
    base = OpportunityInput(
        niche_id="b1",
        niche_slug="boundary",
        title="Boundary",
        market_code="US",
        niche_score=80.0,
        coverage_ratio=0.80,
        signals=[_sig("sb", "emerging", "active", "HIGH", _T1)],
        landscape_market_code="US",
        landscape_confidence="HIGH",
        landscape_competitor_count=3,
        contains_real_data=True,
    )
    # 1. Coverage immediately below (0.7999) and exactly at (0.80) for MEDIUM
    r_cov_7999 = rank_opportunities(
        [base.model_copy(update={"coverage_ratio": 0.7999})], generated_at=_GEN
    )
    assert r_cov_7999.opportunities[0].confidence == "LOW"
    r_cov_80 = rank_opportunities(
        [base.model_copy(update={"coverage_ratio": 0.80})], generated_at=_GEN
    )
    assert r_cov_80.opportunities[0].confidence == "MEDIUM"

    # 2. Coverage immediately below (0.8999) and exactly at (0.90) for HIGH
    r_cov_8999 = rank_opportunities(
        [base.model_copy(update={"coverage_ratio": 0.8999})], generated_at=_GEN
    )
    assert r_cov_8999.opportunities[0].confidence == "MEDIUM"
    r_cov_90 = rank_opportunities(
        [base.model_copy(update={"coverage_ratio": 0.90})], generated_at=_GEN
    )
    assert r_cov_90.opportunities[0].confidence == "HIGH"

    # 3. Available weight immediately below (0.74) and exactly at (0.75) for MEDIUM
    no_comp = base.model_copy(update={"landscape_competitor_count": None, "coverage_ratio": 0.80})
    cfg_74 = RankingWeightsConfig(
        niche_quality=0.34, signal_strength=0.20, data_coverage=0.20, competitive_context=0.26
    )
    cfg_75 = RankingWeightsConfig(
        niche_quality=0.35, signal_strength=0.20, data_coverage=0.20, competitive_context=0.25
    )
    r_w74 = rank_opportunities([no_comp], generated_at=_GEN, config=cfg_74)
    assert r_w74.opportunities[0].available_weight == 0.74
    assert r_w74.opportunities[0].confidence == "LOW"

    r_w75 = rank_opportunities([no_comp], generated_at=_GEN, config=cfg_75)
    assert r_w75.opportunities[0].available_weight == 0.75
    assert r_w75.opportunities[0].confidence == "MEDIUM"
