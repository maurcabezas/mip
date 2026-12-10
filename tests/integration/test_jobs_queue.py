"""Integration tests for PostgreSQL FOR UPDATE SKIP LOCKED job queue (ADR-012)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.storage.base import utc_now
from mip.storage.jobs_repo import (
    claim_next_job,
    complete_job,
    enqueue_job,
    fail_or_retry_job,
    reap_expired_leases,
)
from mip.storage.models.jobs import JobStatus

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_check_constraints_reject_invalid_status_and_attempts(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO background_jobs (id, job_type, status) "
                    "VALUES (gen_random_uuid(), 'test', 'invalid_status')"
                )
            )
            await session.commit()
        await session.rollback()

        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO background_jobs (id, job_type, attempts) "
                    "VALUES (gen_random_uuid(), 'test', -1)"
                )
            )
            await session.commit()
        await session.rollback()


@pytest.mark.asyncio
async def test_global_idempotency_key_deduplicates_enqueue(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        first = await enqueue_job(
            session,
            job_type="sample_seed",
            idempotency_key="seed:2026-12-06",
        )
        second = await enqueue_job(
            session,
            job_type="sample_seed",
            idempotency_key="seed:2026-12-06",
        )
        await session.commit()

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_concurrent_skip_locked_never_double_claims(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await enqueue_job(session, job_type="low", priority=1)
        await enqueue_job(session, job_type="high", priority=10)
        await session.commit()

    async def worker_claim(worker_id: str) -> str | None:
        async with session_factory() as s:
            job = await claim_next_job(s, worker_id=worker_id)
            await asyncio.sleep(0.05)
            await s.commit()
            return str(job.id) if job else None

    claimed_a, claimed_b = await asyncio.gather(
        worker_claim("worker-a"),
        worker_claim("worker-b"),
    )
    assert claimed_a is not None
    assert claimed_b is not None
    assert claimed_a != claimed_b


@pytest.mark.asyncio
async def test_retry_backoff_dead_letter_and_stale_lease_reaper(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = utc_now()
    async with session_factory() as session:
        job = await enqueue_job(session, job_type="flaky", max_attempts=2, scheduled_for=now)
        assert job is not None
        job_id = job.id
        await session.commit()

    # Attempt 1 -> retry_scheduled
    async with session_factory() as session:
        claimed = await claim_next_job(session, worker_id="w1", now=now)
        assert claimed is not None
        assert claimed.attempts == 1
        next_status = await fail_or_retry_job(
            session, job_id=job_id, error_message="boom 1", backoff_seconds=10, now=now
        )
        await session.commit()
    assert next_status == JobStatus.RETRY_SCHEDULED.value

    # Attempt 2 -> dead_letter
    later = now + timedelta(seconds=20)
    async with session_factory() as session:
        claimed2 = await claim_next_job(session, worker_id="w1", now=later)
        assert claimed2 is not None
        assert claimed2.attempts == 2
        final_status = await fail_or_retry_job(
            session, job_id=job_id, error_message="boom 2", now=later
        )
        await session.commit()
    assert final_status == JobStatus.DEAD_LETTER.value

    # Stale lease reaper test
    async with session_factory() as session:
        stale_job = await enqueue_job(session, job_type="stale", max_attempts=3, scheduled_for=now)
        assert stale_job is not None
        await claim_next_job(session, worker_id="crashed-worker", lease_seconds=5, now=now)
        await session.commit()

    async with session_factory() as session:
        reaped = await reap_expired_leases(session, now=now + timedelta(seconds=10))
        await session.commit()
    assert reaped == 1

    async with session_factory() as session:
        reclaimed = await claim_next_job(
            session, worker_id="healthy-worker", now=now + timedelta(seconds=11)
        )
        assert reclaimed is not None
        await complete_job(session, job_id=reclaimed.id, now=now + timedelta(seconds=12))
        await session.commit()
