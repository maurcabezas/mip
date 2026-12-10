"""Integration tests for revision semantics and concurrent ingestion safety."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.providers.base import NormalisedObservationRecord, RawProviderRecord
from mip.providers.sample_seed import SampleSeedProvider
from mip.storage.models.observations import NormalizedObservation
from mip.storage.observations_repo import (
    get_or_create_keyword,
    get_or_create_market,
    insert_raw_observation,
    upsert_normalized_observation,
)
from mip.storage.providers_repo import create_collection_job, ensure_provider_registered

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_revision_lifecycle_and_concurrent_ingestion_safety(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    obs_dt = datetime(2026, 12, 1, tzinfo=UTC)
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    async with session_factory() as session:
        provider = await ensure_provider_registered(session, SampleSeedProvider())
        cjob = await create_collection_job(session, provider_id=provider.id)
        kw = await get_or_create_keyword(session, surface_form="botanical wall art")
        mkt = await get_or_create_market(session, country_code="US")
        raw1 = await insert_raw_observation(
            session,
            job_id=cjob.id,
            provider_id=provider.id,
            record=RawProviderRecord(
                external_key="k1",
                raw_payload={"v": 50},
                payload_hash="h1",
                collected_at=now,
            ),
        )
        rec1 = NormalisedObservationRecord(
            keyword="botanical wall art",
            country_code="US",
            metric_name="search_interest_index",
            metric_scale="relative_index",
            value=50.0,
            granularity="daily",
            observed_at=obs_dt,
            collected_at=now,
        )
        # 1. New observation -> revision 1
        assert (
            await upsert_normalized_observation(
                session,
                raw_id=raw1.id,
                provider_id=provider.id,
                keyword_id=kw.id,
                market_id=mkt.id,
                record=rec1,
            )
            == "inserted"
        )
        # 2. Identical value (even with different raw payload hash) -> skipped
        assert (
            await upsert_normalized_observation(
                session,
                raw_id=raw1.id,
                provider_id=provider.id,
                keyword_id=kw.id,
                market_id=mkt.id,
                record=rec1,
            )
            == "skipped"
        )
        # 3. Changed value -> revision 2
        rec2 = rec1.model_copy(update={"value": 75.0})
        assert (
            await upsert_normalized_observation(
                session,
                raw_id=raw1.id,
                provider_id=provider.id,
                keyword_id=kw.id,
                market_id=mkt.id,
                record=rec2,
            )
            == "revised"
        )
        await session.commit()

    # 4. Genuinely concurrent transactions on a new observation key
    concurrent_dt = datetime(2026, 12, 2, tzinfo=UTC)

    async def concurrent_writer(val: float) -> str:
        async with session_factory() as s:
            raw = await insert_raw_observation(
                s,
                job_id=cjob.id,
                provider_id=provider.id,
                record=RawProviderRecord(
                    external_key=f"conc:{val}",
                    raw_payload={"v": val},
                    payload_hash=f"h:{val}",
                    collected_at=now,
                ),
            )
            outcome = await upsert_normalized_observation(
                s,
                raw_id=raw.id,
                provider_id=provider.id,
                keyword_id=kw.id,
                market_id=mkt.id,
                record=rec1.model_copy(update={"observed_at": concurrent_dt, "value": val}),
            )
            await s.commit()
            return outcome

    await asyncio.gather(concurrent_writer(10.0), concurrent_writer(20.0))

    async with session_factory() as session:
        current_count = await session.execute(
            select(func.count(NormalizedObservation.id)).where(
                NormalizedObservation.observed_at == concurrent_dt,
                NormalizedObservation.is_current.is_(True),
            )
        )
        assert current_count.scalar_one() == 1
