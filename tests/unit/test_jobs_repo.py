"""Unit tests for PostgreSQL FOR UPDATE SKIP LOCKED job queue repository."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from mip.storage.jobs_repo import (
    claim_next_job,
    complete_job,
    enqueue_job,
    fail_or_retry_job,
    list_background_jobs,
    reap_expired_leases,
)
from mip.storage.models.jobs import BackgroundJob, JobStatus


def _make_job(
    *,
    status: str = JobStatus.PENDING.value,
    attempts: int = 0,
    max_attempts: int = 3,
) -> BackgroundJob:
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    return BackgroundJob(
        id=uuid.uuid4(),
        job_type="sample_job",
        payload_json={"k": "v"},
        status=status,
        priority=5,
        scheduled_for=now,
        attempts=attempts,
        max_attempts=max_attempts,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_enqueue_job_created_and_idempotency_conflict() -> None:
    session = AsyncMock()
    created_job = _make_job()

    res_created = MagicMock()
    res_created.scalar_one_or_none.return_value = created_job
    res_conflict = MagicMock()
    res_conflict.scalar_one_or_none.return_value = None
    session.execute.side_effect = [res_created, res_conflict]

    first = await enqueue_job(session, job_type="seed", idempotency_key="seed:1")
    second = await enqueue_job(session, job_type="seed", idempotency_key="seed:1")

    assert first is created_job
    assert second is None
    assert session.execute.await_count == 2


@pytest.mark.asyncio
async def test_claim_next_job_empty_and_claimed() -> None:
    session = AsyncMock()
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    job = _make_job(attempts=0)

    res_empty = MagicMock()
    res_empty.scalar_one_or_none.return_value = None
    res_found = MagicMock()
    res_found.scalar_one_or_none.return_value = job
    session.execute.side_effect = [res_empty, res_found]

    assert await claim_next_job(session, worker_id="w1", now=now) is None
    claimed = await claim_next_job(session, worker_id="w1", lease_seconds=90, now=now)

    assert claimed is job
    assert job.status == JobStatus.RUNNING.value
    assert job.locked_by == "w1"
    assert job.attempts == 1
    assert job.lease_expires_at == now + timedelta(seconds=90)
    session.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_complete_job_executes_update() -> None:
    session = AsyncMock()
    await complete_job(session, job_id=uuid.uuid4())
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_fail_or_retry_job_schedules_retry_then_dead_letter() -> None:
    session = AsyncMock()
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

    retry_job = _make_job(status=JobStatus.RUNNING.value, attempts=1, max_attempts=3)
    res_retry = MagicMock()
    res_retry.scalar_one.return_value = retry_job

    exhausted_job = _make_job(status=JobStatus.RUNNING.value, attempts=3, max_attempts=3)
    res_dead = MagicMock()
    res_dead.scalar_one.return_value = exhausted_job

    session.execute.side_effect = [res_retry, res_dead]

    status1 = await fail_or_retry_job(
        session, job_id=retry_job.id, error_message="timeout", backoff_seconds=30, now=now
    )
    status2 = await fail_or_retry_job(
        session, job_id=exhausted_job.id, error_message="fatal", backoff_seconds=30, now=now
    )

    assert status1 == JobStatus.RETRY_SCHEDULED.value
    assert retry_job.scheduled_for == now + timedelta(seconds=30)
    assert status2 == JobStatus.DEAD_LETTER.value
    assert exhausted_job.finished_at == now


@pytest.mark.asyncio
async def test_reap_expired_leases_requeues_and_dead_letters() -> None:
    session = AsyncMock()
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

    requeue_job = _make_job(status=JobStatus.RUNNING.value, attempts=1, max_attempts=3)
    dead_job = _make_job(status=JobStatus.RUNNING.value, attempts=3, max_attempts=3)

    res = MagicMock()
    res.scalars.return_value.all.return_value = [requeue_job, dead_job]
    session.execute.return_value = res

    reaped = await reap_expired_leases(session, now=now)

    assert reaped == 2
    assert requeue_job.status == JobStatus.RETRY_SCHEDULED.value
    assert dead_job.status == JobStatus.DEAD_LETTER.value
    session.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_list_background_jobs_applies_bounds_and_filters() -> None:
    session = AsyncMock()
    jobs = [_make_job(), _make_job(status=JobStatus.SUCCEEDED.value)]
    res = MagicMock()
    res.scalars.return_value.all.return_value = jobs
    session.execute.return_value = res

    rows = await list_background_jobs(
        session,
        job_types=("run_analytics", "run_clustering"),
        status=JobStatus.SUCCEEDED.value,
        limit=500,
        offset=-10,
    )
    assert rows == jobs
    stmt = session.execute.call_args.args[0]
    assert stmt._limit_clause.value == 100
    assert stmt._offset_clause.value == 0
