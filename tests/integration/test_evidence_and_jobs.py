"""Integration tests for content_evidence deduplication, sample seed, and job reaping."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.sample_seed import SampleSeedProvider
from mip.storage.base import utc_now
from mip.storage.jobs_repo import claim_next_job, enqueue_job
from mip.storage.models.evidence import ContentEvidence
from mip.storage.models.providers import CollectionJob
from mip.storage.providers_repo import create_collection_job, ensure_provider_registered
from mip.worker.main import process_one_job, reap_stale_jobs_and_collections

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_sample_seed_idempotency_and_collection_job_uniqueness(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        _, stats1 = await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        _, stats2 = await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await session.commit()

    assert stats1.items_norm == 10
    assert stats2.items_skipped == 10

    async with session_factory() as session:
        bg = await enqueue_job(session, job_type="seed_sample_data")
        assert bg is not None
        prov = await ensure_provider_registered(session, SampleSeedProvider())
        await create_collection_job(
            session, provider_id=prov.id, background_job_id=bg.id, attempt_number=1
        )
        with pytest.raises(IntegrityError):
            await create_collection_job(
                session, provider_id=prov.id, background_job_id=bg.id, attempt_number=1
            )
        await session.rollback()


@pytest.mark.asyncio
async def test_worker_dispatch_and_stale_collection_reaping(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from mip.config.settings import Settings

    registry = build_provider_registry(Settings(_env_file=None))
    async with session_factory() as session:
        await enqueue_job(session, job_type="seed_sample_data", idempotency_key="worker:seed:1")
        await session.commit()

    processed = await process_one_job(session_factory, registry, worker_id="test-worker")
    assert processed is True

    # Simulate crashed worker leaving a running collection_job
    async with session_factory() as session:
        bg = await enqueue_job(session, job_type="seed_sample_data")
        assert bg is not None
        claimed = await claim_next_job(session, worker_id="dead-worker", lease_seconds=1)
        assert claimed is not None
        claimed.lease_expires_at = utc_now() - timedelta(seconds=10)
        prov = await ensure_provider_registered(session, SampleSeedProvider())
        cj = await create_collection_job(
            session, provider_id=prov.id, background_job_id=bg.id, attempt_number=1
        )
        cj_id = cj.id
        await session.commit()

    reaped = await reap_stale_jobs_and_collections(session_factory)
    assert reaped == 1

    async with session_factory() as session:
        res = await session.execute(select(CollectionJob).where(CollectionJob.id == cj_id))
        assert res.scalar_one().status == "failed"

        ev_count = await session.execute(select(func.count(ContentEvidence.id)))
        assert ev_count.scalar_one() == 0
