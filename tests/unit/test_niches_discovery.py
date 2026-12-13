"""Unit tests for Phase 6.1.1 pure deterministic Niche Discovery domain."""

from __future__ import annotations

import uuid

from mip.niches import (
    NICHE_DISCOVERY_VERSION,
    NICHE_SCORING_VERSION,
    ClusterInput,
    NicheScoringConfig,
    TopicSignalInput,
    discover_niches,
)


def _topic(
    slug: str,
    *,
    provider: str = "sample_seed",
    scale: str = "relative_index",
    classification: str = "Emerging",
    score: float | None = 75.0,
    coverage: float = 0.90,
    is_synthetic: bool = True,
    missing_dims: list[str] | None = None,
) -> TopicSignalInput:
    return TopicSignalInput(
        topic_id=uuid.uuid4(),
        slug=slug,
        title=slug.replace("-", " "),
        market_code="US",
        provider_code=provider,
        metric_name="interest_index",
        metric_scale=scale,
        granularity="monthly",
        classification=classification,
        classification_confidence="HIGH",
        opportunity_score=score,
        coverage_ratio=coverage,
        is_synthetic=is_synthetic,
        missing_dimensions=missing_dims or [],
    )


def test_discover_niches_clusters_singletons_and_determinism() -> None:
    t1 = _topic("botanical-wall-art", score=80.0, coverage=1.0)
    t2 = _topic("botanical-prints", score=70.0, coverage=0.9)
    t3 = _topic("halloween-shirt", classification="Seasonal", score=85.0, coverage=1.0)
    t_declining = _topic("fidget-spinner", classification="Declining", score=40.0)

    cl = ClusterInput(
        cluster_id=uuid.uuid4(),
        label="botanical",
        algorithm="agglomerative_lexical",
        member_topic_ids=[t1.topic_id, t2.topic_id],
        member_weights={t1.topic_id: 0.9, t2.topic_id: 0.8},
    )

    res_a = discover_niches([t1, t2, t3, t_declining], [cl])
    res_b = discover_niches([t1, t2, t3, t_declining], [cl])
    assert res_a == res_b
    assert res_a.discovery_version == NICHE_DISCOVERY_VERSION
    assert res_a.scoring_version == NICHE_SCORING_VERSION
    assert len(res_a.candidates) == 2  # botanical cluster + halloween-shirt singleton

    bot = next(c for c in res_a.candidates if c.title == "botanical")
    assert bot.breadth_count == 2
    assert bot.confidence == "HIGH"
    assert bot.data_origin == "synthetic_only"
    assert bot.contains_synthetic_data is True
    assert bot.contains_real_data is False
    assert bot.niche_score is not None


def test_discover_niches_isolates_incompatible_series_and_tracks_mixed_origin() -> None:
    t_synth = _topic("mug-a", provider="sample_seed", scale="relative_index", is_synthetic=True)
    t_real = _topic("mug-b", provider="sample_seed", scale="relative_index", is_synthetic=False)
    t_wiki = _topic("mug-c", provider="wikimedia", scale="absolute_count", is_synthetic=False)

    cl = ClusterInput(
        cluster_id=uuid.uuid4(),
        label="mugs",
        algorithm="agglomerative_lexical",
        member_topic_ids=[t_synth.topic_id, t_real.topic_id, t_wiki.topic_id],
    )
    res = discover_niches([t_synth, t_real, t_wiki], [cl])
    # t_wiki is in a separate incompatible series and is singleton-eligible, never mixed with mugs
    mugs = next(c for c in res.candidates if c.title == "mugs")
    assert mugs.breadth_count == 2
    assert mugs.data_origin == "mixed"
    assert mugs.contains_synthetic_data is True
    assert mugs.contains_real_data is True


def test_discover_niches_insufficient_data_and_jaccard_overlap_flagging() -> None:
    t1 = _topic("a", score=None, coverage=0.3)
    t2 = _topic("b", score=None, coverage=0.3)
    cl1 = ClusterInput(
        cluster_id=uuid.uuid4(),
        label="cl-one",
        algorithm="agglomerative_lexical",
        member_topic_ids=[t1.topic_id, t2.topic_id],
    )
    cl2 = ClusterInput(
        cluster_id=uuid.uuid4(),
        label="cl-two",
        algorithm="agglomerative_lexical",
        member_topic_ids=[t1.topic_id, t2.topic_id],
    )
    res = discover_niches([t1, t2], [cl1, cl2], config=NicheScoringConfig())
    assert len(res.candidates) == 2
    assert all(c.niche_score is None and c.confidence == "INSUFFICIENT" for c in res.candidates)
    assert res.candidates[0].overlapping_niche_slugs == [res.candidates[1].slug]
