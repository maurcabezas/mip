"""Unit tests for Phase 6.4.1 pure deterministic Early Signal Detection domain."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from mip.signals import (
    SIGNAL_DETECTION_VERSION,
    SeriesIdentity,
    SignalDetectionConfig,
    SignalObservationPoint,
    detect_signals,
)

_IDENTITY = SeriesIdentity(
    provider_code="sample_seed",
    market_code="US",
    metric_name="interest_index",
    metric_scale="relative_index",
    granularity="monthly",
)
_START = datetime(2025, 1, 1, tzinfo=UTC)


def _pts(values: list[float], *, is_synthetic: bool = False) -> list[SignalObservationPoint]:
    return [
        SignalObservationPoint(
            observation_id=f"obs-{i}",
            observed_at=_START + timedelta(days=30 * i),
            value=v,
            is_synthetic=is_synthetic,
        )
        for i, v in enumerate(values)
    ]


def test_emerging_and_order_independence() -> None:
    vals = [10, 10, 10, 10, 10, 10, 11, 12, 13, 16, 18, 20]
    pts = _pts([float(v) for v in vals])
    r1 = detect_signals(pts, series_identity=_IDENTITY)
    r2 = detect_signals(list(reversed(pts)), series_identity=_IDENTITY)
    assert r1 == r2
    assert r1.detection_version == SIGNAL_DETECTION_VERSION
    types = {s.signal_type for s in r1.signals}
    assert "emerging" in types
    assert r1.confidence == "MEDIUM"


def test_declining_signal() -> None:
    vals = [40, 40, 40, 40, 40, 40, 35, 32, 30, 20, 18, 16]
    res = detect_signals(_pts([float(v) for v in vals]), series_identity=_IDENTITY)
    assert "declining" in {s.signal_type for s in res.signals}


def test_seasonal_guard_prevents_emerging_and_anomalous() -> None:
    vals = [10, 10, 10, 10, 10, 10, 11, 12, 13, 16, 18, 50]
    res = detect_signals(
        _pts([float(v) for v in vals], is_synthetic=True),
        series_identity=_IDENTITY,
        seasonal_strength=0.6,
        in_seasonal_peak=True,
    )
    types = {s.signal_type for s in res.signals}
    assert "seasonal_context" in types
    assert "emerging" not in types
    assert "anomalous" not in types
    assert res.data_origin == "synthetic_only"


def test_constant_zero_baseline_and_insufficient_history() -> None:
    zero_res = detect_signals(_pts([0.0] * 12), series_identity=_IDENTITY)
    assert zero_res.signals == []
    assert any("zero" in n.lower() for n in zero_res.notes)

    short_res = detect_signals(_pts([10.0] * 5), series_identity=_IDENTITY)
    assert short_res.confidence == "INSUFFICIENT"
    assert short_res.signals == []

    low_cov = detect_signals(_pts([10.0] * 12), series_identity=_IDENTITY, coverage_ratio=0.5)
    assert low_cov.confidence == "INSUFFICIENT"


def test_config_and_observation_validation() -> None:
    with pytest.raises(ValidationError):
        SignalDetectionConfig(short_window=6, long_window=6)
    with pytest.raises(ValidationError):
        SignalDetectionConfig(min_observations=10, long_window=6)
    with pytest.raises(ValidationError):
        SignalObservationPoint(
            observation_id="bad",
            observed_at=datetime(2025, 1, 1),
            value=1.0,
        )
    dup = _pts([10.0])[0]
    with pytest.raises(ValueError, match="Duplicate observation_id"):
        detect_signals([dup, dup], series_identity=_IDENTITY)


def test_accelerating_decelerating_anomalous_mixed_and_near_zero() -> None:
    # Accelerating: short growth far exceeds long growth
    accel = [10, 10, 10, 10, 10, 10, 10, 10, 10, 15, 16, 17]
    res_accel = detect_signals(_pts([float(v) for v in accel]), series_identity=_IDENTITY)
    assert "accelerating" in {s.signal_type for s in res_accel.signals}

    # Decelerating: long growth positive, short growth flat/lower
    decel = [10, 10, 10, 10, 10, 10, 20, 20, 20, 19, 19, 19]
    res_decel = detect_signals(_pts([float(v) for v in decel]), series_identity=_IDENTITY)
    assert "decelerating" in {s.signal_type for s in res_decel.signals}

    # Anomalous spike outside seasonal peak + mixed provenance
    anom_pts = _pts([10, 11, 10, 9, 10, 11, 10, 9, 10, 11, 10, 45], is_synthetic=False)
    anom_pts[-1] = SignalObservationPoint(
        observation_id=anom_pts[-1].observation_id,
        observed_at=anom_pts[-1].observed_at,
        value=45.0,
        is_synthetic=True,
    )
    res_anom = detect_signals(anom_pts, series_identity=_IDENTITY)
    assert "anomalous" in {s.signal_type for s in res_anom.signals}
    assert res_anom.data_origin == "mixed"
    assert res_anom.contains_synthetic_data is True
    assert res_anom.contains_real_data is True

    # Near-zero baseline below min_baseline_abs suppresses growth %
    near_zero = _pts([1e-9] * 11 + [1.0])
    res_nz = detect_signals(near_zero, series_identity=_IDENTITY)
    assert any("zero" in n.lower() for n in res_nz.notes)
