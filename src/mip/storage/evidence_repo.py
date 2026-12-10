"""Repository for Silver content_evidence (RSS/Atom entries, ADR-014)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.providers.base import NormalisedContentEvidenceRecord
from mip.storage.models.evidence import ContentEvidence


async def upsert_content_evidence(
    session: AsyncSession,
    *,
    raw_id: uuid.UUID,
    provider_id: uuid.UUID,
    job_id: uuid.UUID,
    record: NormalisedContentEvidenceRecord,
) -> bool:
    """Idempotently insert ContentEvidence; returns True if inserted, False if duplicate."""
    stmt = (
        pg_insert(ContentEvidence)
        .values(
            id=uuid.uuid4(),
            raw_id=raw_id,
            provider_id=provider_id,
            job_id=job_id,
            feed_url=record.feed_url,
            external_entry_id=record.external_entry_id,
            entry_hash=record.entry_hash,
            title=record.title,
            canonical_url=record.canonical_url,
            summary_text=record.summary_text,
            language_code=record.language_code,
            categories_json=record.categories,
            published_at=record.published_at,
            collected_at=record.collected_at,
            metadata_json=record.metadata,
        )
        .on_conflict_do_nothing(index_elements=["provider_id", "entry_hash"])
        .returning(ContentEvidence.id)
    )
    res = await session.execute(stmt)
    return res.scalar_one_or_none() is not None


async def query_content_evidence(
    session: AsyncSession,
    *,
    feed_url: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ContentEvidence]:
    """Query normalised RSS/Atom content evidence."""
    stmt = select(ContentEvidence)
    if feed_url:
        stmt = stmt.where(ContentEvidence.feed_url == feed_url)
    if from_date:
        stmt = stmt.where(ContentEvidence.published_at >= from_date)
    if to_date:
        stmt = stmt.where(ContentEvidence.published_at <= to_date)
    stmt = stmt.order_by(ContentEvidence.published_at.desc().nulls_last())
    stmt = stmt.limit(limit).offset(offset)
    res = await session.execute(stmt)
    return list(res.scalars().all())
