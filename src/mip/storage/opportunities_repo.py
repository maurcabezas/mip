"""Append-only repository for Phase 6.5.2 Opportunity Ranking snapshots."""

from __future__ import annotations

import uuid

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord


async def insert_ranking_snapshot(
    session: AsyncSession,
    record: OpportunityRankingSnapshotRecord,
) -> OpportunityRankingSnapshotRecord:
    """Persist a new immutable ranking snapshot (append-only)."""
    session.add(record)
    await session.flush()
    await session.refresh(record)
    return record


async def get_ranking_snapshot(
    session: AsyncSession,
    snapshot_id: uuid.UUID,
) -> OpportunityRankingSnapshotRecord | None:
    """Fetch one persisted ranking snapshot by UUID."""
    stmt = select(OpportunityRankingSnapshotRecord).where(
        OpportunityRankingSnapshotRecord.id == snapshot_id
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_ranking_snapshots(
    session: AsyncSession,
    *,
    limit: int = 20,
    offset: int = 0,
    data_origin: str | None = None,
    config_hash: str | None = None,
) -> list[OpportunityRankingSnapshotRecord]:
    """List persisted ranking snapshots in deterministic newest-first order."""
    stmt = select(OpportunityRankingSnapshotRecord)
    if data_origin is not None:
        stmt = stmt.where(OpportunityRankingSnapshotRecord.data_origin == data_origin)
    if config_hash is not None:
        stmt = stmt.where(OpportunityRankingSnapshotRecord.config_hash == config_hash)
    stmt = (
        stmt.order_by(
            desc(OpportunityRankingSnapshotRecord.created_at),
            desc(OpportunityRankingSnapshotRecord.id),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())
