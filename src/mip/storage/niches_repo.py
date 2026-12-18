"""Repository for immutable Niche Discovery runs and candidate snapshots."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.niches.discovery import NicheDiscoveryResult
from mip.storage.base import utc_now
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheCandidateTopicRecord,
    NicheComparisonRecord,
    NicheDiscoveryRunRecord,
)


async def create_discovery_run(
    session: AsyncSession,
    *,
    market_code: str | None,
    window_code: str,
    discovery_version: str,
    scoring_version: str,
    config_json: dict[str, Any],
) -> NicheDiscoveryRunRecord:
    """Create a pending NicheDiscoveryRunRecord."""
    run = NicheDiscoveryRunRecord(
        id=uuid.uuid4(),
        market_code=market_code.upper() if market_code else None,
        window_code=window_code,
        status="pending",
        candidate_count=0,
        discovery_version=discovery_version,
        scoring_version=scoring_version,
        config_json=config_json,
        created_at=utc_now(),
    )
    session.add(run)
    await session.flush()
    return run


async def get_discovery_run(
    session: AsyncSession,
    run_id: uuid.UUID,
) -> NicheDiscoveryRunRecord | None:
    """Fetch a single NicheDiscoveryRunRecord by ID."""
    stmt = select(NicheDiscoveryRunRecord).where(NicheDiscoveryRunRecord.id == run_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_discovery_runs(
    session: AsyncSession,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[NicheDiscoveryRunRecord]:
    """List discovery runs newest first with deterministic tie-breaker."""
    stmt = (
        select(NicheDiscoveryRunRecord)
        .order_by(NicheDiscoveryRunRecord.created_at.desc(), NicheDiscoveryRunRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list((await session.execute(stmt)).scalars().all())


async def save_discovery_results(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    result: NicheDiscoveryResult,
    evidence_by_topic: dict[uuid.UUID, list[int]],
) -> NicheDiscoveryRunRecord | None:
    """Atomically persist candidates + memberships and mark run succeeded."""
    run = await get_discovery_run(session, run_id)
    if run is None:
        return None
    if run.status == "succeeded":
        return run

    # Clean up any partial candidates from a prior interrupted attempt
    await session.execute(delete(NicheCandidateRecord).where(NicheCandidateRecord.run_id == run_id))

    now = utc_now()
    for cand in result.candidates:
        obs_ids = sorted(
            {oid for m in cand.members for oid in evidence_by_topic.get(m.topic_id, [])}
        )
        rec = NicheCandidateRecord(
            id=uuid.uuid4(),
            run_id=run_id,
            slug=cand.slug,
            title=cand.title,
            source_cluster_id=cand.source_cluster_id,
            market_code=cand.market_code,
            provider_code=cand.provider_code,
            metric_name=cand.metric_name,
            metric_scale=cand.metric_scale,
            granularity=cand.granularity,
            dominant_classification=cand.dominant_classification,
            niche_score=cand.niche_score,
            confidence=cand.confidence,
            breadth_count=cand.breadth_count,
            coverage_ratio=cand.coverage_ratio,
            contains_synthetic_data=cand.contains_synthetic_data,
            contains_real_data=cand.contains_real_data,
            data_origin=cand.data_origin,
            missing_dimensions_json=list(cand.missing_dimensions),
            overlapping_niche_slugs_json=list(cand.overlapping_niche_slugs),
            evidence_observation_ids_json=obs_ids,
            insufficient_data_reason=cand.insufficient_data_reason,
            created_at=now,
        )
        session.add(rec)
        await session.flush()
        for m in cand.members:
            session.add(
                NicheCandidateTopicRecord(
                    niche_id=rec.id,
                    topic_id=m.topic_id,
                    topic_slug=m.slug,
                    topic_title=m.title,
                    role=m.role,
                    weight=m.weight,
                )
            )

    run.status = "succeeded"
    run.candidate_count = len(result.candidates)
    run.completed_at = now
    await session.flush()
    return run


async def mark_discovery_run_failed(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    error_message: str,
) -> None:
    """Mark a non-succeeded discovery run as failed."""
    run = await get_discovery_run(session, run_id)
    if run is None or run.status == "succeeded":
        return
    run.status = "failed"
    run.error_message = error_message[:1000]
    run.completed_at = utc_now()
    await session.flush()


async def list_niche_candidates(
    session: AsyncSession,
    *,
    run_id: uuid.UUID | None = None,
    market_code: str | None = None,
    window_code: str | None = None,
    classification: str | None = None,
    min_score: float | None = None,
    confidence: str | None = None,
    data_origin: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[NicheCandidateRecord]:
    """List persisted niche candidates ordered by niche_score DESC NULLS LAST, id ASC."""
    stmt = (
        select(NicheCandidateRecord)
        .join(NicheDiscoveryRunRecord, NicheDiscoveryRunRecord.id == NicheCandidateRecord.run_id)
        .order_by(
            NicheCandidateRecord.niche_score.desc().nulls_last(),
            NicheCandidateRecord.id.asc(),
        )
    )
    if run_id is not None:
        stmt = stmt.where(NicheCandidateRecord.run_id == run_id)
    if market_code is not None:
        stmt = stmt.where(NicheCandidateRecord.market_code == market_code.upper())
    if window_code is not None:
        stmt = stmt.where(NicheDiscoveryRunRecord.window_code == window_code)
    if classification is not None:
        stmt = stmt.where(NicheCandidateRecord.dominant_classification == classification)
    if min_score is not None:
        stmt = stmt.where(NicheCandidateRecord.niche_score >= min_score)
    if confidence is not None:
        stmt = stmt.where(NicheCandidateRecord.confidence == confidence)
    if data_origin is not None:
        stmt = stmt.where(NicheCandidateRecord.data_origin == data_origin)
    stmt = stmt.limit(limit).offset(offset)
    return list((await session.execute(stmt)).scalars().all())


async def get_niche_candidate_by_id(
    session: AsyncSession,
    niche_id: uuid.UUID,
) -> NicheCandidateRecord | None:
    """Fetch a single NicheCandidateRecord with its constituent topics."""
    stmt = select(NicheCandidateRecord).where(NicheCandidateRecord.id == niche_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_niche_candidates_with_runs(
    session: AsyncSession,
    niche_ids: list[uuid.UUID],
) -> list[tuple[NicheCandidateRecord, NicheDiscoveryRunRecord]]:
    """Load candidate niches and their parent discovery runs in one query."""
    if not niche_ids:
        return []
    stmt = (
        select(NicheCandidateRecord, NicheDiscoveryRunRecord)
        .join(NicheDiscoveryRunRecord, NicheDiscoveryRunRecord.id == NicheCandidateRecord.run_id)
        .where(NicheCandidateRecord.id.in_(niche_ids))
    )
    return [(cand, run) for cand, run in (await session.execute(stmt)).all()]


async def create_niche_comparison(
    session: AsyncSession,
    *,
    comparison_version: str,
    compatibility_status: str,
    confidence: str,
    contains_synthetic_data: bool,
    contains_real_data: bool,
    data_origin: str,
    winner_slug: str | None,
    candidate_niche_ids: list[str],
    compared_slugs: list[str],
    source_run_ids: list[str],
    scoring_versions: dict[str, str],
    result_json: dict[str, Any],
) -> NicheComparisonRecord:
    """Persist an immutable NicheComparisonRecord snapshot."""
    rec = NicheComparisonRecord(
        id=uuid.uuid4(),
        comparison_version=comparison_version,
        compatibility_status=compatibility_status,
        confidence=confidence,
        contains_synthetic_data=contains_synthetic_data,
        contains_real_data=contains_real_data,
        data_origin=data_origin,
        winner_slug=winner_slug,
        candidate_niche_ids_json=candidate_niche_ids,
        compared_slugs_json=compared_slugs,
        source_run_ids_json=source_run_ids,
        scoring_versions_json=scoring_versions,
        result_json=result_json,
        created_at=utc_now(),
    )
    session.add(rec)
    await session.flush()
    return rec


async def get_niche_comparison(
    session: AsyncSession,
    comparison_id: uuid.UUID,
) -> NicheComparisonRecord | None:
    """Retrieve a single persisted NicheComparisonRecord by ID."""
    stmt = select(NicheComparisonRecord).where(NicheComparisonRecord.id == comparison_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_niche_comparisons(
    session: AsyncSession,
    *,
    compatibility_status: str | None = None,
    data_origin: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[NicheComparisonRecord]:
    """List comparison snapshots newest first with deterministic tie-breaker."""
    stmt = (
        select(NicheComparisonRecord)
        .order_by(NicheComparisonRecord.created_at.desc(), NicheComparisonRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if compatibility_status is not None:
        stmt = stmt.where(NicheComparisonRecord.compatibility_status == compatibility_status)
    if data_origin is not None:
        stmt = stmt.where(NicheComparisonRecord.data_origin == data_origin)
    return list((await session.execute(stmt)).scalars().all())
