"""Unit tests for Phase 6.3.4.1 pure deterministic Landscape Snapshot domain."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mip.competitors.landscape import (
    LANDSCAPE_SNAPSHOT_VERSION,
    LandscapeScope,
    build_landscape_snapshot,
)
from mip.competitors.models import CompetitiveMetricsConfig, ListingObservation

_T1 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
_T2 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
_GEN = datetime(2026, 12, 19, 14, 0, tzinfo=UTC)


def _obs(
    obs_id: str,
    comp_key: str,
    *,
    ext_listing_id: str | None = "L1",
    price: float | None = 20.0,
    currency: str | None = "USD",
    observed_at: datetime = _T1,
    is_synthetic: bool = False,
) -> ListingObservation:
    return ListingObservation(
        observation_id=obs_id,
        competitor_key=comp_key,
        external_listing_id=ext_listing_id,
        title=f"Item {obs_id}",
        category="Apparel",
        asking_price=price,
        currency=currency,
        observed_at=observed_at,
        collected_at=observed_at,
        source_type="csv_import",
        source_ref="batch-1",
        is_synthetic=is_synthetic,
    )


def test_landscape_snapshot_latest_selection_and_order_independence() -> None:
    observations = [
        _obs("o1", "etsy:id:1", ext_listing_id="L1", price=10.0, observed_at=_T1),
        _obs("o2", "etsy:id:1", ext_listing_id="L1", price=25.0, observed_at=_T2),
        _obs("o3", "etsy:id:1", ext_listing_id=None, price=15.0, observed_at=_T1),
        _obs("o4", "etsy:id:2", ext_listing_id="L2", price=30.0, currency="EUR", is_synthetic=True),
    ]
    scope = LandscapeScope(platform_code="etsy")
    s1 = build_landscape_snapshot(observations, scope=scope, generated_at=_GEN)
    s2 = build_landscape_snapshot(list(reversed(observations)), scope=scope, generated_at=_GEN)
    assert s1 == s2
    assert s1.snapshot_version == LANDSCAPE_SNAPSHOT_VERSION
    assert s1.is_observed_sample_only is True
    assert s1.competitor_count == 2
    assert s1.observation_count == 4
    assert s1.identified_listing_count == 2
    assert s1.unidentified_observation_count == 1
    assert s1.provenance.data_origin == "mixed"

    # Latest observation for L1 should be 25.0 (not 10.0)
    usd = next(d for d in s1.overall_price_distributions if d.currency == "USD")
    assert usd.count == 2
    assert usd.maximum == 25.0
    assert usd.minimum == 15.0

    assert any("synthetic" in lim.lower() for lim in s1.limitations)
    assert any("external_listing_id" in lim for lim in s1.limitations)


def test_landscape_snapshot_empty_and_validation() -> None:
    scope = LandscapeScope()
    cfg = CompetitiveMetricsConfig(min_observations_low=3)
    snap = build_landscape_snapshot([], scope=scope, generated_at=_GEN, config=cfg)
    assert snap.competitor_count == 0
    assert snap.observation_count == 0
    assert snap.confidence.level == "INSUFFICIENT"
    assert any("insufficient" in lim.lower() for lim in snap.limitations)

    with pytest.raises(ValueError, match="timezone-aware"):
        build_landscape_snapshot([], scope=scope, generated_at=datetime(2026, 12, 19, 14, 0))

    dup = _obs("same", "etsy:id:1")
    with pytest.raises(ValueError, match="Duplicate observation_id"):
        build_landscape_snapshot([dup, dup], scope=scope, generated_at=_GEN)


def test_landscape_competitor_isolation_and_tie_breaking() -> None:
    t_col_early = datetime(2026, 12, 10, 12, 5, tzinfo=UTC)
    t_col_late = datetime(2026, 12, 10, 12, 10, tzinfo=UTC)
    observations = [
        ListingObservation(
            observation_id="a1",
            competitor_key="etsy:id:1",
            external_listing_id="SHARED-L1",
            title="Item A1",
            asking_price=10.0,
            currency="USD",
            observed_at=_T2,
            collected_at=t_col_early,
            source_type="csv_import",
            source_ref="b1",
        ),
        ListingObservation(
            observation_id="a2",
            competitor_key="etsy:id:1",
            external_listing_id="SHARED-L1",
            title="Item A2",
            asking_price=19.0,
            currency="USD",
            observed_at=_T2,
            collected_at=t_col_late,
            source_type="csv_import",
            source_ref="b2",
        ),
        ListingObservation(
            observation_id="b1",
            competitor_key="etsy:id:2",
            external_listing_id="SHARED-L1",
            title="Item B1",
            asking_price=30.0,
            currency="USD",
            observed_at=_T2,
            collected_at=t_col_early,
            source_type="csv_import",
            source_ref="b1",
        ),
    ]
    snap = build_landscape_snapshot(observations, scope=LandscapeScope(), generated_at=_GEN)
    assert snap.competitor_count == 2
    assert snap.identified_listing_count == 2
    usd = next(d for d in snap.overall_price_distributions if d.currency == "USD")
    assert usd.count == 2
    assert usd.minimum == 19.0
    assert usd.maximum == 30.0


def test_landscape_unidentified_and_provenance_variants() -> None:
    unid_obs = [
        _obs("u1", "etsy:id:1", ext_listing_id=None, price=12.0, is_synthetic=False),
        _obs("u2", "etsy:id:1", ext_listing_id=None, price=14.0, is_synthetic=False),
    ]
    real_snap = build_landscape_snapshot(unid_obs, scope=LandscapeScope(), generated_at=_GEN)
    assert real_snap.identified_listing_count == 0
    assert real_snap.unidentified_observation_count == 2
    assert real_snap.provenance.data_origin == "real_only"
    assert not any("synthetic" in lim.lower() for lim in real_snap.limitations)

    synth_obs = [_obs("s1", "etsy:id:1", is_synthetic=True)]
    synth_snap = build_landscape_snapshot(synth_obs, scope=LandscapeScope(), generated_at=_GEN)
    assert synth_snap.provenance.data_origin == "synthetic_only"
    assert any("synthetic" in lim.lower() for lim in synth_snap.limitations)
