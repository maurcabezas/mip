"""Analytics orchestration services: deterministic topic analytics & semantic clustering."""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.classification import classify_topic
from mip.analytics.clustering import ClusterItem, cluster_items
from mip.analytics.config import (
    ANALYTICS_VERSION,
    SCORING_FORMULA_VERSION,
    AnalyticsThresholds,
    ClusteringConfig,
    ScoringWeights,
)
from mip.analytics.embeddings import BaseEmbeddingClient, build_embedding_client
from mip.analytics.scoring import OpportunityInputs, compute_opportunity_score
from mip.analytics.seasonality import analyze_seasonality
from mip.analytics.timeseries import ObservationPoint, analyze_timeseries
from mip.config.settings import Settings
from mip.storage.analytics_repo import (
    ensure_topics_for_all_keywords,
    get_cached_embeddings,
    get_topic_market_count,
    get_topic_observation_rows,
    list_topic_market_scopes,
    replace_semantic_clusters,
    upsert_embeddings,
    upsert_opportunity_score,
    upsert_trend_classification,
)


async def run_topic_analytics(
    session: AsyncSession,
    *,
    settings: Settings,
    topic_ids: list[uuid.UUID] | None = None,
    market_code: str | None = None,
    window_code: str = "12m",
) -> dict[str, int]:
    """Compute and idempotently persist trend classifications and opportunity scores."""
    await ensure_topics_for_all_keywords(session)
    scopes = await list_topic_market_scopes(session, topic_ids=topic_ids, market_code=market_code)
    thresholds = AnalyticsThresholds()
    weights = ScoringWeights()
    config_version = settings.MIP_ANALYTICS_CONFIG_VERSION

    processed = 0
    for topic_id, market_id in scopes:
        rows = await get_topic_observation_rows(session, topic_id=topic_id, market_id=market_id)
        if not rows:
            continue

        # Group by (metric_scale, granularity) and select the richest homogeneous series.
        combo_counts = Counter((obs.metric_scale, obs.granularity) for obs, _ in rows)
        dominant_scale, dominant_granularity = combo_counts.most_common(1)[0][0]
        points = [
            ObservationPoint(
                observation_id=obs.id,
                observed_at=obs.observed_at,
                value=obs.value,
                granularity=cast(Literal["daily", "weekly", "monthly"], obs.granularity),
                metric_scale=obs.metric_scale,
                provider_code=prov_code,
            )
            for obs, prov_code in rows
            if obs.metric_scale == dominant_scale and obs.granularity == dominant_granularity
        ]

        ts_metrics = analyze_timeseries(points, window_code=window_code, thresholds=thresholds)
        full_ts = analyze_timeseries(points, window_code="5y", thresholds=thresholds)
        seasonality = analyze_seasonality(
            points, coverage_ratio=full_ts.coverage_ratio, thresholds=thresholds
        )
        provider_count = len({p.provider_code for p in points})
        classification = classify_topic(
            ts_metrics, seasonality, provider_count=provider_count, thresholds=thresholds
        )
        market_count = await get_topic_market_count(session, topic_id=topic_id)
        score = compute_opportunity_score(
            ts_metrics,
            seasonality,
            classification,
            inputs=OpportunityInputs(provider_count=provider_count, market_count=market_count),
            weights=weights,
            config_version=config_version,
        )

        await upsert_trend_classification(
            session,
            topic_id=topic_id,
            market_id=market_id,
            window_code=window_code,
            classification=classification.classification,
            confidence=classification.confidence,
            analytics_version=ANALYTICS_VERSION,
            config_version=config_version,
            metrics_json={
                "timeseries": ts_metrics.model_dump(mode="json"),
                "seasonality": seasonality.model_dump(mode="json"),
                "reasons": classification.reasons,
                "insufficient_data_reason": classification.insufficient_data_reason,
            },
        )
        await upsert_opportunity_score(
            session,
            topic_id=topic_id,
            market_id=market_id,
            window_code=window_code,
            total_score=score.total_score,
            confidence=score.confidence,
            formula_version=SCORING_FORMULA_VERSION,
            config_version=config_version,
            dimensions_json={
                "score_band": score.score_band,
                "raw_inputs": score.raw_inputs,
                "normalized_subscores": score.normalized_subscores,
                "effective_weights": score.effective_weights,
                "contributions": score.contributions,
                "evidence_ids": score.evidence_ids,
                "insufficient_data_reason": score.insufficient_data_reason,
            },
            missing_dimensions=score.missing_dimensions,
        )
        processed += 1

    return {"scopes_processed": processed}


async def run_semantic_clustering(
    session: AsyncSession,
    *,
    settings: Settings,
    embedding_client: BaseEmbeddingClient | None = None,
) -> dict[str, int | str]:
    """Cluster active topics using cached/computed embeddings or lexical fallback."""
    topics = await ensure_topics_for_all_keywords(session)
    items = [ClusterItem(subject_id=t.id, label=t.title, subject_type="topic") for t in topics]
    client = embedding_client or build_embedding_client(settings)

    vectors: dict[uuid.UUID, list[float]] | None = None
    if client.provider_name != "none" and client.dimensions > 0 and items:
        subject_ids = [it.subject_id for it in items]
        cached = await get_cached_embeddings(
            session,
            subject_type="topic",
            subject_ids=subject_ids,
            model_name=client.model_name,
            model_version=client.model_version,
        )
        missing = [it for it in items if it.subject_id not in cached]
        if missing:
            computed_vecs = await asyncio.to_thread(
                client.embed_texts, [it.label for it in missing]
            )
            if len(computed_vecs) != len(missing):
                raise ValueError(
                    f"Embedding count mismatch: expected {len(missing)}, got {len(computed_vecs)}"
                )
            for vec in computed_vecs:
                if len(vec) != client.dimensions:
                    raise ValueError(
                        f"Embedding dimension mismatch: expected {client.dimensions}, "
                        f"got {len(vec)}"
                    )
            new_map = {it.subject_id: vec for it, vec in zip(missing, computed_vecs, strict=True)}
            await upsert_embeddings(
                session,
                subject_type="topic",
                vectors=new_map,
                model_name=client.model_name,
                model_version=client.model_version,
                dimensions=client.dimensions,
            )
            cached.update(new_map)
        vectors = cached

    cfg = ClusteringConfig(
        embedding_similarity_threshold=settings.MIP_CLUSTERING_SIMILARITY_THRESHOLD,
        lexical_similarity_threshold=settings.MIP_LEXICAL_SIMILARITY_THRESHOLD,
    )
    run_result = cluster_items(items, embeddings=vectors, config=cfg)
    created = await replace_semantic_clusters(
        session,
        run_result=run_result,
        config_json={
            "embedding_provider": client.provider_name,
            "model_name": client.model_name,
            "similarity_threshold": run_result.similarity_threshold,
        },
    )
    return {
        "topics_clustered": len(items),
        "clusters_created": len(created),
        "algorithm": run_result.algorithm,
    }
