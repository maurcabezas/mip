"""Unit tests for Phase 6.3.1 pure deterministic Competitive Intelligence domain."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from mip.competitors import (
    COMPETITIVE_DOMAIN_VERSION,
    CompetitiveMetricsConfig,
    CompetitorIdentity,
    ListingObservation,
    assess_evidence_confidence,
    compute_catalogue_characteristics,
    compute_identity_key,
    compute_listing_changes,
    compute_price_distributions,
    summarize_provenance,
)

_T1 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
_T2 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _obs(
    obs_id: str,
    *,
    listing_id: str | None = None,
    price: float | None = 20.0,
    currency: str | None = "USD",
    category: str | None = "Apparel",
    attributes: dict[str, object] | None = None,
    availability: str | None = "in_stock",
    is_synthetic: bool = False,
    observed_at: datetime = _T1,
) -> ListingObservation:
    return ListingObservation(
        observation_id=obs_id,
        competitor_key="etsy:id:123",
        external_listing_id=listing_id or obs_id,
        title=f"Item {obs_id}",
        category=category,
        attributes=attributes or {},
        asking_price=price,
        currency=currency,
        availability_status=availability,
        observed_at=observed_at,
        collected_at=observed_at,
        source_type="csv_import",
        source_ref="batch-1",
        is_synthetic=is_synthetic,
    )


def test_identity_keys_and_normalisation() -> None:
    assert COMPETITIVE_DOMAIN_VERSION == "v1.0"
    id_ext = CompetitorIdentity(
        canonical_name="Acme Prints",
        platform_code=" Etsy ",
        external_id="12345",
        normalized_domain="WWW.AcmePrints.com.",
    )
    k_ext = compute_identity_key(id_ext)
    assert k_ext.key == "etsy:id:12345"
    assert k_ext.match_kind == "platform_external_id"
    assert k_ext.confirmed_identity is True

    id_dom = CompetitorIdentity(
        canonical_name="Acme Prints",
        platform_code="shopify",
        normalized_domain="www.acme.example",
    )
    k_dom = compute_identity_key(id_dom)
    assert k_dom.key == "shopify:domain:acme.example"
    assert k_dom.confirmed_identity is True

    id_name = CompetitorIdentity(canonical_name="Botanical Studio!", platform_code="etsy")
    k_name = compute_identity_key(id_name)
    assert k_name.key == "etsy:name:botanical-studio"
    assert k_name.match_kind == "name_candidate"
    assert k_name.confirmed_identity is False


def test_observation_validation_and_immutability() -> None:
    obs = _obs("o1", price=19.99, currency="usd")
    assert obs.currency == "USD"
    with pytest.raises(ValidationError):
        obs.asking_price = 25.0  # type: ignore[misc]

    with pytest.raises(ValidationError):
        _obs("bad-price", price=-1.0)
    with pytest.raises(ValidationError):
        _obs("nan-price", price=float("nan"))
    with pytest.raises(ValidationError):
        _obs("bad-curr", price=10.0, currency="US")
    with pytest.raises(ValidationError):
        _obs("no-curr", price=10.0, currency=None)
    with pytest.raises(ValidationError):
        ListingObservation(
            observation_id="naive",
            competitor_key="etsy:id:1",
            title="Naive",
            observed_at=datetime(2026, 12, 1, 12, 0),
            collected_at=_T1,
            source_type="csv",
            source_ref="r1",
        )


def test_price_distributions_currency_separation_and_determinism() -> None:
    observations = [
        _obs("u1", price=10.0, currency="USD"),
        _obs("u2", price=20.0, currency="USD"),
        _obs("u3", price=30.0, currency="USD"),
        _obs("u4", price=None, currency=None),
        _obs("e1", price=15.0, currency="EUR"),
    ]
    d1 = compute_price_distributions(observations)
    d2 = compute_price_distributions(list(reversed(observations)))
    assert d1 == d2
    assert len(d1) == 2
    eur, usd = d1[0], d1[1]
    assert eur.currency == "EUR" and eur.count == 1 and eur.median == 15.0
    assert usd.currency == "USD" and usd.count == 3 and usd.median == 20.0


def test_catalogue_changes_provenance_and_confidence() -> None:
    prev = [
        _obs("p1", listing_id="L1", price=10.0, attributes={"material": "cotton"}),
        _obs("p2", listing_id="L2", price=20.0, availability="in_stock", is_synthetic=True),
    ]
    curr = [
        _obs("c1", listing_id="L1", price=12.5, attributes={"material": "cotton"}, observed_at=_T2),
        _obs("c3", listing_id="L3", price=30.0, category="Mugs", observed_at=_T2),
    ]
    changes = compute_listing_changes(prev, curr)
    assert changes.newly_observed == ["L3"]
    assert changes.no_longer_observed == ["L2"]
    assert changes.absence_implies_removal is False
    assert len(changes.price_changes) == 1
    assert changes.price_changes[0].delta == 2.5

    cat = compute_catalogue_characteristics(prev + curr)
    assert cat.observed_listing_count == 3
    assert cat.observed_category_count == 2
    assert cat.is_observed_sample_only is True

    prov = summarize_provenance(prev)
    assert prov.data_origin == "mixed"
    assert prov.contains_synthetic_data is True
    assert prov.contains_real_data is True

    cfg = CompetitiveMetricsConfig(
        min_observations_low=3, min_observations_medium=5, min_observations_high=10
    )
    assert assess_evidence_confidence([], cfg).level == "INSUFFICIENT"
    assert assess_evidence_confidence(prev, cfg).level == "INSUFFICIENT"
    assert assess_evidence_confidence(prev + curr, cfg).level == "LOW"


def test_duplicate_observation_ids_and_percentiles_and_boundaries() -> None:
    o1 = _obs("dup", price=10.0)
    o2 = _obs("dup", price=20.0)
    with pytest.raises(ValueError, match="Duplicate observation_id"):
        compute_price_distributions([o1, o2])

    # Even sample size linear interpolation
    even_obs = [_obs(f"e{i}", price=float(p)) for i, p in enumerate([10, 20, 30, 40])]
    dist = compute_price_distributions(even_obs)[0]
    assert dist.count == 4
    assert dist.minimum == 10.0
    assert dist.p25 == 17.5
    assert dist.median == 25.0
    assert dist.p75 == 32.5
    assert dist.maximum == 40.0

    # Empty later snapshot flags no_longer_observed without implying removal
    changes = compute_listing_changes(even_obs, [])
    assert len(changes.no_longer_observed) == 4
    assert changes.newly_observed == []
    assert changes.absence_implies_removal is False

    # Confidence MEDIUM and HIGH boundaries
    cfg = CompetitiveMetricsConfig(
        min_observations_low=2,
        min_observations_medium=4,
        min_observations_high=6,
        min_price_completeness_medium=0.5,
        min_price_completeness_high=0.8,
    )
    assert assess_evidence_confidence(even_obs, cfg).level == "MEDIUM"
    six_obs = [_obs(f"h{i}", price=15.0) for i in range(6)]
    assert assess_evidence_confidence(six_obs, cfg).level == "HIGH"

    # Platform isolation for identical names
    k1 = compute_identity_key(CompetitorIdentity(canonical_name="Glow Co", platform_code="etsy"))
    k2 = compute_identity_key(CompetitorIdentity(canonical_name="Glow Co", platform_code="shopify"))
    assert k1.key != k2.key
    assert not k1.confirmed_identity and not k2.confirmed_identity


def test_normalize_domain_variants_and_ports() -> None:
    from mip.competitors import normalize_domain

    assert normalize_domain("example.com") == "example.com"
    assert normalize_domain("EXAMPLE.COM") == "example.com"
    assert normalize_domain("example.com.") == "example.com"
    assert normalize_domain("shop.example.com") == "shop.example.com"

    for bad in ("example.com:443", "example.com:8080", "https://example.com", "a/b", "a b"):
        with pytest.raises(ValueError, match="Invalid domain format"):
            normalize_domain(bad)
