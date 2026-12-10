"""Repositories for Bronze raw_observations and Silver normalized_observations."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.providers.base import NormalisedObservationRecord, RawProviderRecord
from mip.storage.models.catalog import GeographicMarket, Keyword
from mip.storage.models.observations import NormalizedObservation, RawObservation


async def get_or_create_keyword(
    session: AsyncSession,
    *,
    surface_form: str,
    language_code: str = "en",
) -> Keyword:
    """Get or create a canonicalised Keyword."""
    canonical = " ".join(surface_form.strip().lower().split())
    stmt = (
        pg_insert(Keyword)
        .values(
            id=uuid.uuid4(),
            canonical_text=canonical,
            surface_form=surface_form.strip(),
            language_code=language_code,
        )
        .on_conflict_do_nothing(index_elements=["canonical_text", "language_code"])
    )
    await session.execute(stmt)
    res = await session.execute(
        select(Keyword).where(
            Keyword.canonical_text == canonical,
            Keyword.language_code == language_code,
        )
    )
    return res.scalar_one()


async def get_or_create_market(
    session: AsyncSession,
    *,
    country_code: str,
    region_code: str = "",
) -> GeographicMarket:
    """Get or create a GeographicMarket."""
    cc = country_code.strip().upper() or "GLOBAL"
    rc = region_code.strip().upper()
    stmt = (
        pg_insert(GeographicMarket)
        .values(
            id=uuid.uuid4(),
            country_code=cc,
            region_code=rc,
            name=f"{cc}-{rc}" if rc else cc,
            currency_code=None,
        )
        .on_conflict_do_nothing(index_elements=["country_code", "region_code"])
    )
    await session.execute(stmt)
    res = await session.execute(
        select(GeographicMarket).where(
            GeographicMarket.country_code == cc,
            GeographicMarket.region_code == rc,
        )
    )
    return res.scalar_one()


async def insert_raw_observation(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    provider_id: uuid.UUID,
    record: RawProviderRecord,
) -> RawObservation:
    """Persist an immutable Bronze RawObservation."""
    row = RawObservation(
        id=uuid.uuid4(),
        job_id=job_id,
        provider_id=provider_id,
        external_key=record.external_key,
        raw_payload=record.raw_payload,
        payload_hash=record.payload_hash,
        source_metadata_json=record.source_metadata,
        collected_at=record.collected_at,
    )
    session.add(row)
    await session.flush()
    return row


async def upsert_normalized_observation(
    session: AsyncSession,
    *,
    raw_id: uuid.UUID,
    provider_id: uuid.UUID,
    keyword_id: uuid.UUID,
    market_id: uuid.UUID,
    record: NormalisedObservationRecord,
) -> Literal["inserted", "skipped", "revised"]:
    """Concurrency-safe revision upsert using pg_advisory_xact_lock + FOR UPDATE."""
    lock_key = (
        f"{provider_id}:{keyword_id}:{market_id}:"
        f"{record.metric_name}:{record.granularity}:{record.observed_at.isoformat()}"
    )
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )

    current_stmt = (
        select(NormalizedObservation)
        .where(
            NormalizedObservation.provider_id == provider_id,
            NormalizedObservation.keyword_id == keyword_id,
            NormalizedObservation.market_id == market_id,
            NormalizedObservation.metric_name == record.metric_name,
            NormalizedObservation.granularity == record.granularity,
            NormalizedObservation.observed_at == record.observed_at,
            NormalizedObservation.is_current.is_(True),
        )
        .with_for_update()
    )
    res = await session.execute(current_stmt)
    existing = res.scalar_one_or_none()

    if existing is None:
        session.add(
            NormalizedObservation(
                raw_id=raw_id,
                provider_id=provider_id,
                keyword_id=keyword_id,
                market_id=market_id,
                metric_name=record.metric_name,
                metric_scale=record.metric_scale,
                value=record.value,
                granularity=record.granularity,
                observed_at=record.observed_at,
                collected_at=record.collected_at,
                revision_seq=1,
                is_current=True,
                supersedes_id=None,
            )
        )
        await session.flush()
        return "inserted"

    if existing.value == record.value:
        return "skipped"

    existing.is_current = False
    await session.flush()

    session.add(
        NormalizedObservation(
            raw_id=raw_id,
            provider_id=provider_id,
            keyword_id=keyword_id,
            market_id=market_id,
            metric_name=record.metric_name,
            metric_scale=record.metric_scale,
            value=record.value,
            granularity=record.granularity,
            observed_at=record.observed_at,
            collected_at=record.collected_at,
            revision_seq=existing.revision_seq + 1,
            is_current=True,
            supersedes_id=existing.id,
        )
    )
    await session.flush()
    return "revised"


async def query_current_observations(
    session: AsyncSession,
    *,
    keyword: str | None = None,
    provider_code: str | None = None,
    country_code: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[NormalizedObservation]:
    """Query current (is_current=True) numerical observations."""
    stmt = select(NormalizedObservation).where(NormalizedObservation.is_current.is_(True))
    if keyword:
        canonical = " ".join(keyword.strip().lower().split())
        stmt = stmt.join(Keyword, Keyword.id == NormalizedObservation.keyword_id).where(
            Keyword.canonical_text == canonical
        )
    if provider_code:
        from mip.storage.models.providers import Provider

        stmt = stmt.join(Provider, Provider.id == NormalizedObservation.provider_id).where(
            Provider.code == provider_code
        )
    if country_code:
        stmt = stmt.join(
            GeographicMarket, GeographicMarket.id == NormalizedObservation.market_id
        ).where(GeographicMarket.country_code == country_code.strip().upper())
    if from_date:
        stmt = stmt.where(NormalizedObservation.observed_at >= from_date)
    if to_date:
        stmt = stmt.where(NormalizedObservation.observed_at <= to_date)
    stmt = stmt.order_by(NormalizedObservation.observed_at.desc()).limit(limit).offset(offset)
    res = await session.execute(stmt)
    return list(res.scalars().all())
