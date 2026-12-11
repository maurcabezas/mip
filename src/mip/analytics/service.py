"""Analytics orchestration services: deterministic topic analytics & semantic clustering."""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, Field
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
from mip.analytics.timeseries import (
    WINDOW_DAYS,
    ObservationPoint,
    TimeSeriesMetrics,
    analyze_timeseries,
    compute_moving_average_series,
    slice_points_to_window,
)
from mip.config.settings import Settings
from mip.storage.analytics_repo import (
    ensure_topics_for_all_keywords,
    get_cached_embeddings,
    get_topic_market_count,
    get_topic_observation_rows,
    list_topic_market_scopes,
    list_topic_timeseries_rows,
    replace_semantic_clusters,
    upsert_embeddings,
    upsert_opportunity_score,
    upsert_trend_classification,
)
from mip.storage.models.analytics import Topic
from mip.storage.models.observations import NormalizedObservation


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


class TopicSummary(BaseModel):
    """Domain summary of a market topic."""

    id: uuid.UUID
    slug: str
    title: str
    description: str | None = None
    status: str
    created_at: datetime


class SeriesDescriptor(BaseModel):
    """Metadata describing a single compatible observation series."""

    provider_code: str
    market_code: str
    metric_name: str
    metric_scale: str
    granularity: Literal["daily", "weekly", "monthly"]
    is_relative_index: bool
    is_synthetic: bool
    point_count: int
    history_start: datetime
    history_end: datetime


class MovingAverageConfig(BaseModel):
    """Explicit moving-average window and EMA configuration."""

    sma_short_window: int
    sma_long_window: int
    ema_span: int
    ema_init: Literal["first_observation"] = "first_observation"


class TimeSeriesPoint(BaseModel):
    """Single historical observation point with optional moving-average overlays."""

    observation_id: int
    observed_at: datetime
    value: float
    sma_short: float | None = None
    sma_long: float | None = None
    ema: float | None = None
    is_outlier: bool = False


class TopicTimeSeriesResult(BaseModel):
    """Topic historical time series with strict provider/metric/market isolation."""

    topic: TopicSummary
    requested_window: str
    available_series: list[SeriesDescriptor]
    selected_series: SeriesDescriptor | None = None
    moving_average_config: MovingAverageConfig | None = None
    metrics: TimeSeriesMetrics | None = None
    points: list[TimeSeriesPoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def build_topic_timeseries(
    topic: Topic,
    rows: list[tuple[NormalizedObservation, str, str, dict[str, Any]]],
    *,
    window_code: str = "24m",
    market_code: str | None = None,
    provider_code: str | None = None,
    metric_name: str | None = None,
    metric_scale: str | None = None,
    granularity: str | None = None,
) -> TopicTimeSeriesResult:
    """Build a single-series TopicTimeSeriesResult without mixing incompatible scales."""
    topic_resp = TopicSummary(
        id=topic.id,
        slug=topic.slug,
        title=topic.title,
        description=topic.description,
        status=topic.status,
        created_at=topic.created_at,
    )
    if not rows:
        return TopicTimeSeriesResult(
            topic=topic_resp,
            requested_window=window_code,
            available_series=[],
            warnings=["No current observations are available for this topic."],
        )

    grouped: dict[
        tuple[str, str, str, str, Literal["daily", "weekly", "monthly"]],
        list[tuple[NormalizedObservation, dict[str, Any]]],
    ] = defaultdict(list)
    for obs, prov, mkt, meta in rows:
        gran = cast(Literal["daily", "weekly", "monthly"], obs.granularity)
        grouped[(prov, mkt.upper(), obs.metric_name, obs.metric_scale, gran)].append((obs, meta))

    descriptors: list[SeriesDescriptor] = []
    for (prov, mkt, m_name, m_scale, gran), items in grouped.items():
        ordered_obs = sorted((o for o, _ in items), key=lambda o: o.observed_at)
        is_synth = prov == "sample_seed" or any(bool(m.get("is_synthetic")) for _, m in items)
        descriptors.append(
            SeriesDescriptor(
                provider_code=prov,
                market_code=mkt,
                metric_name=m_name,
                metric_scale=m_scale,
                granularity=gran,
                is_relative_index=(m_scale == "relative_index"),
                is_synthetic=is_synth,
                point_count=len(ordered_obs),
                history_start=ordered_obs[0].observed_at,
                history_end=ordered_obs[-1].observed_at,
            )
        )

    descriptors.sort(
        key=lambda d: (
            -d.point_count,
            d.provider_code,
            d.market_code,
            d.metric_name,
            d.metric_scale,
            d.granularity,
        )
    )

    mkt_filter = market_code.upper() if market_code else None
    matching = [
        d
        for d in descriptors
        if (mkt_filter is None or d.market_code == mkt_filter)
        and (provider_code is None or d.provider_code == provider_code)
        and (metric_name is None or d.metric_name == metric_name)
        and (metric_scale is None or d.metric_scale == metric_scale)
        and (granularity is None or d.granularity == granularity)
    ]
    if not matching:
        return TopicTimeSeriesResult(
            topic=topic_resp,
            requested_window=window_code,
            available_series=descriptors,
            warnings=["No compatible observation series matched the requested filters."],
        )

    selected = matching[0]
    key = (
        selected.provider_code,
        selected.market_code,
        selected.metric_name,
        selected.metric_scale,
        selected.granularity,
    )
    all_points = [
        ObservationPoint(
            observation_id=obs.id,
            observed_at=obs.observed_at,
            value=obs.value,
            granularity=selected.granularity,
            metric_scale=selected.metric_scale,
            provider_code=selected.provider_code,
        )
        for obs, _ in grouped[key]
    ]
    metrics = analyze_timeseries(all_points, window_code=window_code)
    windowed = sorted(slice_points_to_window(all_points, window_code), key=lambda p: p.observed_at)
    overlays = compute_moving_average_series(
        [p.value for p in windowed], granularity=selected.granularity
    )
    short_win = 3 if selected.granularity == "monthly" else 7
    long_win = 12 if selected.granularity == "monthly" else 30
    ma_config = MovingAverageConfig(
        sma_short_window=short_win,
        sma_long_window=long_win,
        ema_span=short_win,
    )
    points_resp = [
        TimeSeriesPoint(
            observation_id=pt.observation_id,
            observed_at=pt.observed_at,
            value=pt.value,
            sma_short=ov.sma_short,
            sma_long=ov.sma_long,
            ema=ov.ema,
            is_outlier=ov.is_outlier,
        )
        for pt, ov in zip(windowed, overlays, strict=True)
    ]

    warnings: list[str] = []
    if selected.is_synthetic:
        warnings.append(
            "Synthetic sample data: observations are generated for demonstration and testing."
        )
    if selected.is_relative_index:
        warnings.append(
            "Values represent a relative index (0-100), not absolute search or sales volume."
        )
    if metrics.span_days < WINDOW_DAYS[window_code] * 0.9:
        warnings.append(
            f"Available history ({metrics.span_days:.0f} days) is shorter than the requested "
            f"'{window_code}' window ({WINDOW_DAYS[window_code]} days)."
        )
    if metrics.missing_points > 0:
        warnings.append(
            f"Series has {metrics.missing_points} missing observation(s) "
            f"(coverage: {metrics.coverage_ratio:.0%})."
        )
    has_explicit_filter = any(
        x is not None for x in (market_code, provider_code, metric_name, metric_scale, granularity)
    )
    if len(descriptors) > 1 and not has_explicit_filter:
        warnings.append(
            f"Multiple compatible series exist ({len(descriptors)}); "
            f"selected '{selected.provider_code}/{selected.market_code}/{selected.metric_name}' "
            f"({selected.metric_scale}) by default."
        )

    return TopicTimeSeriesResult(
        topic=topic_resp,
        requested_window=window_code,
        available_series=descriptors,
        selected_series=selected,
        moving_average_config=ma_config,
        metrics=metrics,
        points=points_resp,
        warnings=warnings,
    )


async def get_topic_timeseries(
    session: AsyncSession,
    *,
    topic: Topic,
    window_code: str = "24m",
    market_code: str | None = None,
    provider_code: str | None = None,
    metric_name: str | None = None,
    metric_scale: str | None = None,
    granularity: str | None = None,
) -> TopicTimeSeriesResult:
    """Fetch observations for a topic and build a single-series TopicTimeSeriesResult."""
    rows = await list_topic_timeseries_rows(session, topic_id=topic.id)
    return build_topic_timeseries(
        topic,
        rows,
        window_code=window_code,
        market_code=market_code,
        provider_code=provider_code,
        metric_name=metric_name,
        metric_scale=metric_scale,
        granularity=granularity,
    )
