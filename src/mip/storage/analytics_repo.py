"""Database repository for topics, trend classifications, opportunity scores, and clusters."""

from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.clustering import ClusteringRunResult
from mip.storage.base import utc_now
from mip.storage.models.analytics import (
    ClusterMembership,
    Embedding,
    OpportunityScore,
    SemanticCluster,
    Topic,
    TopicKeyword,
    TrendClassification,
)
from mip.storage.models.catalog import GeographicMarket, Keyword
from mip.storage.models.observations import NormalizedObservation, RawObservation
from mip.storage.models.providers import Provider


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:240] or "topic"


async def ensure_topics_for_all_keywords(session: AsyncSession) -> list[Topic]:
    """Ensure every canonical Keyword has a corresponding Topic and TopicKeyword link."""
    kw_rows = (await session.execute(select(Keyword).order_by(Keyword.canonical_text))).scalars()
    for kw in kw_rows:
        slug = _slugify(kw.canonical_text)
        t_stmt = (
            pg_insert(Topic)
            .values(
                id=uuid.uuid4(),
                slug=slug,
                title=kw.surface_form,
                status="active",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            .on_conflict_do_nothing(index_elements=["slug"])
        )
        await session.execute(t_stmt)
        topic = (await session.execute(select(Topic).where(Topic.slug == slug))).scalar_one()
        tk_stmt = (
            pg_insert(TopicKeyword)
            .values(topic_id=topic.id, keyword_id=kw.id, weight=1.0, source="auto")
            .on_conflict_do_nothing(index_elements=["topic_id", "keyword_id"])
        )
        await session.execute(tk_stmt)

    res = await session.execute(select(Topic).where(Topic.status == "active").order_by(Topic.slug))
    return list(res.scalars().all())


async def list_topic_market_scopes(
    session: AsyncSession,
    *,
    topic_ids: list[uuid.UUID] | None = None,
    market_code: str | None = None,
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Return distinct (topic_id, market_id) pairs that have current observations."""
    stmt = (
        select(TopicKeyword.topic_id, NormalizedObservation.market_id)
        .join(NormalizedObservation, NormalizedObservation.keyword_id == TopicKeyword.keyword_id)
        .join(GeographicMarket, GeographicMarket.id == NormalizedObservation.market_id)
        .where(NormalizedObservation.is_current.is_(True))
        .distinct()
    )
    if topic_ids:
        stmt = stmt.where(TopicKeyword.topic_id.in_(topic_ids))
    if market_code:
        stmt = stmt.where(GeographicMarket.country_code == market_code.upper())
    res = await session.execute(stmt)
    return [(row[0], row[1]) for row in res.all()]


async def get_topic_observation_rows(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
    market_id: uuid.UUID,
) -> list[tuple[NormalizedObservation, str]]:
    """Fetch current observations + provider code for a (topic_id, market_id) scope."""
    stmt = (
        select(NormalizedObservation, Provider.code)
        .join(TopicKeyword, TopicKeyword.keyword_id == NormalizedObservation.keyword_id)
        .join(Provider, Provider.id == NormalizedObservation.provider_id)
        .where(
            TopicKeyword.topic_id == topic_id,
            NormalizedObservation.market_id == market_id,
            NormalizedObservation.is_current.is_(True),
        )
        .order_by(NormalizedObservation.observed_at.asc())
    )
    res = await session.execute(stmt)
    return [(row[0], str(row[1])) for row in res.all()]


async def get_topic_market_count(session: AsyncSession, *, topic_id: uuid.UUID) -> int:
    """Count distinct geographic markets with current observations for a topic."""
    stmt = (
        select(func.count(func.distinct(NormalizedObservation.market_id)))
        .join(TopicKeyword, TopicKeyword.keyword_id == NormalizedObservation.keyword_id)
        .where(TopicKeyword.topic_id == topic_id, NormalizedObservation.is_current.is_(True))
    )
    return int((await session.execute(stmt)).scalar_one())


async def list_topic_timeseries_rows(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
) -> list[tuple[NormalizedObservation, str, str, dict[str, Any]]]:
    """Fetch current observations with provider, market, and raw source metadata for a topic."""
    stmt = (
        select(
            NormalizedObservation,
            Provider.code,
            GeographicMarket.country_code,
            RawObservation.source_metadata_json,
        )
        .join(TopicKeyword, TopicKeyword.keyword_id == NormalizedObservation.keyword_id)
        .join(Provider, Provider.id == NormalizedObservation.provider_id)
        .join(GeographicMarket, GeographicMarket.id == NormalizedObservation.market_id)
        .join(RawObservation, RawObservation.id == NormalizedObservation.raw_id)
        .where(
            TopicKeyword.topic_id == topic_id,
            NormalizedObservation.is_current.is_(True),
        )
        .order_by(NormalizedObservation.observed_at.asc(), NormalizedObservation.id.asc())
    )
    res = await session.execute(stmt)
    return [(row[0], str(row[1]), str(row[2]), dict(row[3] or {})) for row in res.all()]


async def upsert_trend_classification(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
    market_id: uuid.UUID,
    window_code: str,
    classification: str,
    confidence: str,
    analytics_version: str,
    config_version: str,
    metrics_json: dict[str, Any],
) -> TrendClassification:
    """Idempotently upsert a TrendClassification for (topic, market, window, versions)."""
    now = utc_now()
    stmt = (
        pg_insert(TrendClassification)
        .values(
            id=uuid.uuid4(),
            topic_id=topic_id,
            market_id=market_id,
            window_code=window_code,
            classification=classification,
            confidence=confidence,
            analytics_version=analytics_version,
            config_version=config_version,
            metrics_json=metrics_json,
            computed_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_trend_classifications_scope_version",
            set_={
                "classification": classification,
                "confidence": confidence,
                "metrics_json": metrics_json,
                "computed_at": now,
            },
        )
        .returning(TrendClassification)
    )
    return (await session.execute(stmt)).scalar_one()


async def upsert_opportunity_score(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
    market_id: uuid.UUID,
    window_code: str = "12m",
    total_score: float | None,
    confidence: str,
    formula_version: str,
    config_version: str,
    dimensions_json: dict[str, Any],
    missing_dimensions: list[str],
) -> OpportunityScore:
    """Idempotently upsert an OpportunityScore for (topic, market, window, versions)."""
    now = utc_now()
    stmt = (
        pg_insert(OpportunityScore)
        .values(
            id=uuid.uuid4(),
            topic_id=topic_id,
            market_id=market_id,
            window_code=window_code,
            total_score=total_score,
            confidence=confidence,
            formula_version=formula_version,
            config_version=config_version,
            dimensions_json=dimensions_json,
            missing_dimensions=missing_dimensions,
            computed_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_opportunity_scores_scope_version",
            set_={
                "total_score": total_score,
                "confidence": confidence,
                "dimensions_json": dimensions_json,
                "missing_dimensions": missing_dimensions,
                "computed_at": now,
            },
        )
        .returning(OpportunityScore)
    )
    return (await session.execute(stmt)).scalar_one()


async def get_cached_embeddings(
    session: AsyncSession,
    *,
    subject_type: str,
    subject_ids: list[uuid.UUID],
    model_name: str,
    model_version: str,
) -> dict[uuid.UUID, list[float]]:
    """Load cached embeddings for the exact model_name and model_version."""
    if not subject_ids:
        return {}
    stmt = select(Embedding).where(
        Embedding.subject_type == subject_type,
        Embedding.subject_id.in_(subject_ids),
        Embedding.model_name == model_name,
        Embedding.model_version == model_version,
    )
    res = await session.execute(stmt)
    return {row.subject_id: list(row.vector) for row in res.scalars().all()}


async def upsert_embeddings(
    session: AsyncSession,
    *,
    subject_type: str,
    vectors: dict[uuid.UUID, list[float]],
    model_name: str,
    model_version: str,
    dimensions: int,
) -> None:
    """Idempotently persist newly computed embeddings after validating dimensions."""
    if dimensions <= 0:
        raise ValueError(f"Embedding dimensions must be positive, got {dimensions}")
    now = utc_now()
    for subject_id, vec in vectors.items():
        if len(vec) != dimensions:
            raise ValueError(
                f"Embedding vector length {len(vec)} does not match declared {dimensions}"
            )
        if not all(math.isfinite(x) for x in vec):
            raise ValueError("Embedding vector contains non-finite values")
        stmt = (
            pg_insert(Embedding)
            .values(
                id=uuid.uuid4(),
                subject_type=subject_type,
                subject_id=subject_id,
                model_name=model_name,
                model_version=model_version,
                dimensions=dimensions,
                vector=vec,
                created_at=now,
            )
            .on_conflict_do_nothing(constraint="uq_embeddings_subject_model")
        )
        await session.execute(stmt)


async def replace_semantic_clusters(
    session: AsyncSession,
    *,
    run_result: ClusteringRunResult,
    config_json: dict[str, Any],
) -> list[SemanticCluster]:
    """Mark prior clusters non-current and persist the new clustering run atomically."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('mip_semantic_clusters_replace'))")
    )
    await session.execute(
        update(SemanticCluster).where(SemanticCluster.is_current.is_(True)).values(is_current=False)
    )
    run_id = uuid.uuid4()
    created: list[SemanticCluster] = []
    for cl in run_result.clusters:
        sc = SemanticCluster(
            id=uuid.uuid4(),
            run_id=run_id,
            label=cl.label,
            algorithm=run_result.algorithm,
            algorithm_version=run_result.algorithm_version,
            config_json=config_json,
            coherence_score=cl.coherence_score,
            member_count=len(cl.members),
            is_current=True,
            created_at=utc_now(),
        )
        session.add(sc)
        await session.flush()
        for member in cl.members:
            session.add(
                ClusterMembership(
                    cluster_id=sc.id,
                    subject_type=member.subject_type,
                    subject_id=member.subject_id,
                    distance_to_centroid=member.distance_to_centroid,
                    membership_prob=member.membership_prob,
                )
            )
        created.append(sc)
    return created


async def list_topics(session: AsyncSession, *, limit: int = 100, offset: int = 0) -> list[Topic]:
    stmt = select(Topic).order_by(Topic.title.asc()).limit(limit).offset(offset)
    return list((await session.execute(stmt)).scalars().all())


async def get_topic_by_id(session: AsyncSession, topic_id: uuid.UUID) -> Topic | None:
    return (await session.execute(select(Topic).where(Topic.id == topic_id))).scalar_one_or_none()


async def list_trend_classifications(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID | None = None,
    classification: str | None = None,
    window_code: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[TrendClassification]:
    stmt = select(TrendClassification)
    if topic_id is not None:
        stmt = stmt.where(TrendClassification.topic_id == topic_id)
    if classification is not None:
        stmt = stmt.where(TrendClassification.classification == classification)
    if window_code is not None:
        stmt = stmt.where(TrendClassification.window_code == window_code)
    stmt = stmt.order_by(TrendClassification.computed_at.desc()).limit(limit).offset(offset)
    return list((await session.execute(stmt)).scalars().all())


async def list_opportunity_scores(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID | None = None,
    window_code: str | None = None,
    min_score: float | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[OpportunityScore]:
    stmt = select(OpportunityScore)
    if topic_id is not None:
        stmt = stmt.where(OpportunityScore.topic_id == topic_id)
    if window_code is not None:
        stmt = stmt.where(OpportunityScore.window_code == window_code)
    if min_score is not None:
        stmt = stmt.where(OpportunityScore.total_score >= min_score)
    stmt = (
        stmt.order_by(
            OpportunityScore.total_score.desc().nulls_last(),
            OpportunityScore.computed_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_current_clusters(
    session: AsyncSession, *, limit: int = 100, offset: int = 0
) -> list[tuple[SemanticCluster, list[ClusterMembership]]]:
    stmt = (
        select(SemanticCluster)
        .where(SemanticCluster.is_current.is_(True))
        .order_by(SemanticCluster.member_count.desc(), SemanticCluster.label.asc())
        .limit(limit)
        .offset(offset)
    )
    clusters = list((await session.execute(stmt)).scalars().all())
    if not clusters:
        return []
    cluster_ids = [cl.id for cl in clusters]
    m_stmt = select(ClusterMembership).where(ClusterMembership.cluster_id.in_(cluster_ids))
    by_cluster: dict[uuid.UUID, list[ClusterMembership]] = defaultdict(list)
    for member in (await session.execute(m_stmt)).scalars().all():
        by_cluster[member.cluster_id].append(member)
    return [(cl, by_cluster.get(cl.id, [])) for cl in clusters]
