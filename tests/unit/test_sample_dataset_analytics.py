"""Deterministic verification that synthetic_sample_v2 produces expected classifications."""

from __future__ import annotations

import uuid
from collections import defaultdict

import pytest

from mip.analytics.classification import classify_topic
from mip.analytics.clustering import ClusterItem, cluster_items
from mip.analytics.scoring import OpportunityInputs, compute_opportunity_score
from mip.analytics.seasonality import analyze_seasonality
from mip.analytics.timeseries import ObservationPoint, analyze_timeseries
from mip.providers.base import CollectionRequest, NormalisedObservationRecord
from mip.providers.sample_seed import SampleSeedProvider


@pytest.mark.asyncio
async def test_synthetic_sample_v2_produces_expected_classifications_and_clusters() -> None:
    provider = SampleSeedProvider()
    raws = [r async for r in provider.collect(CollectionRequest())]
    records = [r for r in provider.normalise(raws[0]) if isinstance(r, NormalisedObservationRecord)]

    by_keyword: dict[str, list[ObservationPoint]] = defaultdict(list)
    for idx, rec in enumerate(records, start=1):
        by_keyword[rec.keyword].append(
            ObservationPoint(
                observation_id=idx,
                observed_at=rec.observed_at,
                value=rec.value,
                granularity=rec.granularity,
                metric_scale=rec.metric_scale,
                provider_code=provider.code,
            )
        )

    expected_labels = {
        "halloween gothic t-shirt": "Seasonal",
        "minimalist coffee mug": "Evergreen",
        "botanical wall art": "Emerging",
        "botanical wall art prints": "Emerging",
        "minimalist botanical wall art": "Rising",
        "fidget spinner vintage": "Declining",
        "solar eclipse poster": "Event-driven",
        "new ceramic vase": "Unclassified",
    }
    assert set(by_keyword.keys()) == set(expected_labels.keys())

    for kw, expected_label in expected_labels.items():
        pts = by_keyword[kw]
        ts = analyze_timeseries(pts, window_code="24m")
        full_ts = analyze_timeseries(pts, window_code="5y")
        seas = analyze_seasonality(pts, coverage_ratio=full_ts.coverage_ratio)
        cls = classify_topic(ts, seas, provider_count=1)
        opp = compute_opportunity_score(
            ts, seas, cls, inputs=OpportunityInputs(provider_count=1, market_count=1)
        )

        assert cls.classification == expected_label, (
            f"{kw}: expected {expected_label}, got {cls.classification} "
            f"(growth={ts.growth_rate_pct}, cv={ts.volatility_cv}, fs={seas.seasonal_strength})"
        )
        if expected_label == "Seasonal":
            assert seas.is_seasonal is True
            assert 10 in seas.peak_months
            assert 9 in seas.lead_in_months
        if expected_label == "Event-driven":
            assert seas.is_seasonal is False
        if expected_label == "Unclassified":
            assert cls.confidence == "INSUFFICIENT"
            assert opp.total_score is None
        else:
            assert opp.total_score is not None
            assert "competition" in opp.missing_dimensions

    # Also verify minimalist coffee mug classifies as Evergreen under the 12m window
    mug_pts = by_keyword["minimalist coffee mug"]
    mug_ts_12m = analyze_timeseries(mug_pts, window_code="12m")
    mug_full_ts = analyze_timeseries(mug_pts, window_code="5y")
    mug_seas = analyze_seasonality(mug_pts, coverage_ratio=mug_full_ts.coverage_ratio)
    mug_cls_12m = classify_topic(mug_ts_12m, mug_seas, provider_count=1)
    assert mug_cls_12m.classification == "Evergreen"

    items = [ClusterItem(subject_id=uuid.uuid4(), label=kw) for kw in expected_labels]
    clustered = cluster_items(items)
    assert clustered.algorithm == "agglomerative_lexical"
    botanical_clusters = [
        cl for cl in clustered.clusters if any("botanical" in m.label for m in cl.members)
    ]
    assert len(botanical_clusters) == 1
    assert {m.label for m in botanical_clusters[0].members} == {
        "botanical wall art",
        "botanical wall art prints",
        "minimalist botanical wall art",
    }
