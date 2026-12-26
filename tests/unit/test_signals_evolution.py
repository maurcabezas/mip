"""Unit tests for Phase 6.4.3a pure signal evolution and window-aware hashing."""

from __future__ import annotations

from mip.signals.evolution import (
    EvolutionSnapshot,
    SignalEvolutionConfig,
    evaluate_signal_evolution,
)
from mip.signals.models import SeriesIdentity, SignalDetectionConfig
from mip.signals.service import compute_config_hash, compute_signal_fingerprint


def _snap(
    sig_id: str,
    fp: str,
    *,
    window_code: str | None = "24m",
    config_hash: str = "h1",
    confidence: str = "MEDIUM",
    short_growth: float | None = 20.0,
    robust_z: float | None = 1.0,
) -> EvolutionSnapshot:
    return EvolutionSnapshot(
        signal_id=sig_id,
        signal_fingerprint=fp,
        topic_id="t1",
        provider_code="sample_seed",
        market_code="US",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
        signal_type="emerging",
        detection_version="v1.0",
        window_code=window_code,
        config_hash=config_hash,
        confidence=confidence,
        short_growth_pct=short_growth,
        robust_z_score=robust_z,
    )


def test_window_code_changes_config_hash_and_fingerprint() -> None:
    cfg = SignalDetectionConfig()
    h_12m = compute_config_hash(cfg, window_code="12m")
    h_24m = compute_config_hash(cfg, window_code="24m")
    assert h_12m != h_24m
    assert h_24m == compute_config_hash(cfg, window_code="24m")

    ident = SeriesIdentity(
        provider_code="sample_seed",
        market_code="US",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
    )
    fp_12m = compute_signal_fingerprint(
        series_identity=ident,
        signal_type="emerging",
        detection_version="v1.0",
        config_hash=h_12m,
        evidence_observation_ids=["o1", "o2"],
    )
    fp_24m = compute_signal_fingerprint(
        series_identity=ident,
        signal_type="emerging",
        detection_version="v1.0",
        config_hash=h_24m,
        evidence_observation_ids=["o1", "o2"],
    )
    assert fp_12m != fp_24m


def test_evolution_strengthening_weakening_active_and_conflict() -> None:
    cfg = SignalEvolutionConfig(growth_delta_pp=5.0, z_delta=0.5)
    prev = _snap("s1", "fp1", short_growth=20.0, robust_z=1.0)

    # Strengthening
    d_str = evaluate_signal_evolution(
        prev, _snap("s2", "fp2", short_growth=30.0, robust_z=2.0), config=cfg
    )
    assert d_str.target_state == "strengthening"
    assert "prev_signal_id=s1" in d_str.reason

    # Weakening (also verify negative growth magnitude)
    d_wk = evaluate_signal_evolution(
        _snap("s1", "fp1", short_growth=-30.0, robust_z=-2.0),
        _snap("s2", "fp2", short_growth=-20.0, robust_z=-1.0),
        config=cfg,
    )
    assert d_wk.target_state == "weakening"

    # Conflicting metrics -> active
    d_conf = evaluate_signal_evolution(
        prev, _snap("s2", "fp2", short_growth=30.0, robust_z=0.2), config=cfg
    )
    assert d_conf.target_state == "active"
    assert "Conflicting" in d_conf.reason

    # Neutral continuation -> active
    d_act = evaluate_signal_evolution(
        prev, _snap("s2", "fp2", short_growth=21.0, robust_z=1.1), config=cfg
    )
    assert d_act.target_state == "active"


def test_evolution_guards_incompatible_missing_and_repeated() -> None:
    prev = _snap("s1", "fp1")

    # Repeated fingerprint
    assert evaluate_signal_evolution(prev, _snap("s2", "fp1")).target_state is None

    # Incompatible window
    assert (
        evaluate_signal_evolution(prev, _snap("s2", "fp2", window_code="12m")).comparable is False
    )
    # Missing window
    assert evaluate_signal_evolution(prev, _snap("s2", "fp2", window_code=None)).comparable is False

    # Insufficient confidence
    assert (
        evaluate_signal_evolution(prev, _snap("s2", "fp2", confidence="INSUFFICIENT")).target_state
        is None
    )

    # Missing metrics -> no_change (None)
    assert (
        evaluate_signal_evolution(
            _snap("s1", "fp1", short_growth=None, robust_z=None),
            _snap("s2", "fp2", short_growth=None, robust_z=None),
        ).target_state
        is None
    )
