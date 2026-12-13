"""Service converting persisted MIP analytics/clusters into Phase 6.1.1 inputs."""

from __future__ import annotations

import uuid
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.service import get_topic_timeseries
from mip.niches.discovery import ClusterInput, TopicSignalInput
from mip.storage.analytics_repo import (
    list_current_clusters,
    list_opportunity_scores,
    list_topics,
    list_trend_classifications,
)
from mip.storage.models.catalog import GeographicMarket


async def load_discovery_inputs(
    session: AsyncSession,
    *,
    market_code: str | None = None,
    window_code: str = "24m",
) -> tuple[list[TopicSignalInput], list[ClusterInput], dict[uuid.UUID, list[int]]]:
    """Load persisted topics, clusters, and analytics into pure discovery inputs."""
    topics = await list_topics(session, limit=500, offset=0)
    trends = await list_trend_classifications(session, window_code=window_code, limit=500, offset=0)
    opps = await list_opportunity_scores(session, window_code=window_code, limit=500, offset=0)
    mkt_rows = (await session.execute(select(GeographicMarket))).scalars().all()
    mkt_code_by_id = {m.id: m.country_code for m in mkt_rows}

    trend_by_topic: dict[uuid.UUID, Any] = {}
    for t in trends:
        if market_code and mkt_code_by_id.get(t.market_id, "").upper() != market_code.upper():
            continue
        trend_by_topic.setdefault(t.topic_id, t)

    opp_by_topic: dict[uuid.UUID, Any] = {}
    for o in opps:
        if market_code and mkt_code_by_id.get(o.market_id, "").upper() != market_code.upper():
            continue
        opp_by_topic.setdefault(o.topic_id, o)

    signals: list[TopicSignalInput] = []
    evidence_by_topic: dict[uuid.UUID, list[int]] = {}

    for topic in topics:
        ts_res = await get_topic_timeseries(
            session,
            topic=topic,
            window_code=window_code,
            market_code=market_code,
        )
        sel = ts_res.selected_series
        metrics = ts_res.metrics
        if sel is None or metrics is None:
            continue

        tr = trend_by_topic.get(topic.id)
        op = opp_by_topic.get(topic.id)
        evidence_by_topic[topic.id] = list(metrics.evidence_observation_ids)

        signals.append(
            TopicSignalInput(
                topic_id=topic.id,
                slug=topic.slug,
                title=topic.title,
                market_code=sel.market_code,
                provider_code=sel.provider_code,
                metric_name=sel.metric_name,
                metric_scale=sel.metric_scale,
                granularity=sel.granularity,
                classification=tr.classification if tr else "Unclassified",
                classification_confidence=cast(
                    Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"],
                    tr.confidence if tr else "INSUFFICIENT",
                ),
                opportunity_score=op.total_score if op else None,
                coverage_ratio=metrics.coverage_ratio,
                is_synthetic=sel.is_synthetic,
                missing_dimensions=list(op.missing_dimensions) if op else [],
            )
        )

    raw_clusters = await list_current_clusters(session)
    clusters = [
        ClusterInput(
            cluster_id=cl.id,
            label=cl.label,
            algorithm=cl.algorithm,
            member_topic_ids=[m.subject_id for m in members if m.subject_type == "topic"],
            member_weights={
                m.subject_id: m.membership_prob for m in members if m.subject_type == "topic"
            },
        )
        for cl, members in raw_clusters
    ]
    return signals, clusters, evidence_by_topic
