"""PostgreSQL FOR UPDATE SKIP LOCKED job queue repository (ADR-012)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.base import utc_now
from mip.storage.models.jobs import BackgroundJob, JobStatus


async def enqueue_job(
    session: AsyncSession,
    *,
    job_type: str,
    payload: dict[str, Any] | None = None,
    priority: int = 0,
    scheduled_for: datetime | None = None,
    max_attempts: int = 3,
    idempotency_key: str | None = None,
) -> BackgroundJob | None:
    """Enqueue a background job; returns None if global idempotency_key already exists."""
    now = utc_now()
    stmt = (
        pg_insert(BackgroundJob)
        .values(
            id=uuid.uuid4(),
            job_type=job_type,
            payload_json=payload or {},
            status=JobStatus.PENDING.value,
            priority=priority,
            scheduled_for=scheduled_for or now,
            attempts=0,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(
            index_elements=["idempotency_key"],
            index_where=BackgroundJob.idempotency_key.is_not(None),
        )
        .returning(BackgroundJob)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def claim_next_job(
    session: AsyncSession,
    *,
    worker_id: str,
    lease_seconds: int = 60,
    now: datetime | None = None,
) -> BackgroundJob | None:
    """Atomically claim the highest-priority due job using FOR UPDATE SKIP LOCKED."""
    current = now or utc_now()
    candidate_stmt = (
        select(BackgroundJob)
        .where(
            BackgroundJob.status.in_([JobStatus.PENDING.value, JobStatus.RETRY_SCHEDULED.value]),
            BackgroundJob.scheduled_for <= current,
        )
        .order_by(
            BackgroundJob.priority.desc(),
            BackgroundJob.scheduled_for.asc(),
            BackgroundJob.created_at.asc(),
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(candidate_stmt)
    job = result.scalar_one_or_none()
    if job is None:
        return None

    job.status = JobStatus.RUNNING.value
    job.locked_by = worker_id
    job.locked_at = current
    job.lease_expires_at = current + timedelta(seconds=lease_seconds)
    job.attempts += 1
    job.updated_at = current
    await session.flush()
    return job


async def complete_job(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    now: datetime | None = None,
) -> None:
    """Mark a running job as succeeded."""
    current = now or utc_now()
    stmt = (
        update(BackgroundJob)
        .where(BackgroundJob.id == job_id)
        .values(
            status=JobStatus.SUCCEEDED.value,
            locked_by=None,
            lease_expires_at=None,
            updated_at=current,
            finished_at=current,
        )
    )
    await session.execute(stmt)


async def fail_or_retry_job(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    error_message: str,
    backoff_seconds: int = 30,
    now: datetime | None = None,
) -> str:
    """Schedule retry with exponential backoff or move to dead_letter when exhausted."""
    current = now or utc_now()
    result = await session.execute(
        select(BackgroundJob).where(BackgroundJob.id == job_id).with_for_update()
    )
    job = result.scalar_one()

    job.last_error = error_message
    job.locked_by = None
    job.lease_expires_at = None
    job.updated_at = current

    if job.attempts >= job.max_attempts:
        job.status = JobStatus.DEAD_LETTER.value
        job.finished_at = current
    else:
        delay = backoff_seconds * (2 ** max(job.attempts - 1, 0))
        job.status = JobStatus.RETRY_SCHEDULED.value
        job.scheduled_for = current + timedelta(seconds=delay)

    await session.flush()
    return job.status


async def reap_expired_leases(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Requeue running jobs whose leases have expired (or dead-letter if exhausted)."""
    current = now or utc_now()
    stmt = (
        select(BackgroundJob)
        .where(
            BackgroundJob.status == JobStatus.RUNNING.value,
            BackgroundJob.lease_expires_at < current,
        )
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(stmt)
    expired = list(result.scalars().all())
    for job in expired:
        job.locked_by = None
        job.lease_expires_at = None
        job.updated_at = current
        if job.attempts >= job.max_attempts:
            job.status = JobStatus.DEAD_LETTER.value
            job.finished_at = current
        else:
            job.status = JobStatus.RETRY_SCHEDULED.value
            job.scheduled_for = current
    await session.flush()
    return len(expired)


async def list_background_jobs(
    session: AsyncSession,
    *,
    job_types: Sequence[str] | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[BackgroundJob]:
    """List background jobs ordered newest-first with bounded pagination and optional filters."""
    bounded_limit = max(1, min(limit, 100))
    bounded_offset = max(0, offset)
    stmt = select(BackgroundJob)
    if job_types:
        stmt = stmt.where(BackgroundJob.job_type.in_(list(job_types)))
    if status is not None:
        stmt = stmt.where(BackgroundJob.status == status)
    stmt = (
        stmt.order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc())
        .limit(bounded_limit)
        .offset(bounded_offset)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())
