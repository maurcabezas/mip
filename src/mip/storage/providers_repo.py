"""Repositories for providers, provider_configs, and collection_jobs."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.providers.base import BaseProvider
from mip.storage.base import utc_now
from mip.storage.models.providers import CollectionJob, Provider, ProviderConfig


async def ensure_provider_registered(
    session: AsyncSession,
    provider: BaseProvider,
    *,
    default_rpm: int = 60,
) -> Provider:
    """Upsert provider and default provider_configs row if missing."""
    now = utc_now()
    stmt = (
        pg_insert(Provider)
        .values(
            id=uuid.uuid4(),
            code=provider.code,
            name=provider.name,
            tier=provider.capabilities.tier,
            capabilities_json=provider.capabilities.model_dump(mode="json"),
            is_enabled=True,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["code"])
    )
    await session.execute(stmt)
    res = await session.execute(select(Provider).where(Provider.code == provider.code))
    db_provider = res.scalar_one()

    cfg_stmt = (
        pg_insert(ProviderConfig)
        .values(
            id=uuid.uuid4(),
            provider_id=db_provider.id,
            config_json={},
            rate_limit_rpm=default_rpm,
            schedule_cron=None,
            health_status="healthy",
            consecutive_failures=0,
        )
        .on_conflict_do_nothing(index_elements=["provider_id"])
    )
    await session.execute(cfg_stmt)
    return db_provider


async def create_collection_job(
    session: AsyncSession,
    *,
    provider_id: uuid.UUID,
    background_job_id: uuid.UUID | None = None,
    attempt_number: int = 1,
    request_metadata: dict[str, Any] | None = None,
) -> CollectionJob:
    """Create a running CollectionJob domain record."""
    job = CollectionJob(
        id=uuid.uuid4(),
        provider_id=provider_id,
        background_job_id=background_job_id,
        attempt_number=attempt_number,
        status="running",
        request_metadata_json=request_metadata or {},
        started_at=utc_now(),
    )
    session.add(job)
    await session.flush()
    return job


async def finish_collection_job(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    status: str,
    items_raw: int,
    items_norm: int,
    items_quarantined: int,
    error_summary: str | None = None,
) -> None:
    """Finalize a CollectionJob with outcome counts."""
    await session.execute(
        update(CollectionJob)
        .where(CollectionJob.id == job_id)
        .values(
            status=status,
            finished_at=utc_now(),
            items_raw=items_raw,
            items_norm=items_norm,
            items_quarantined=items_quarantined,
            error_summary=error_summary,
        )
    )


async def fail_orphaned_collection_jobs(
    session: AsyncSession,
    *,
    background_job_id: uuid.UUID,
    reason: str = "worker_lease_expired",
) -> int:
    """Mark any running CollectionJob for a reaped background job as failed."""
    res = await session.execute(
        update(CollectionJob)
        .where(
            CollectionJob.background_job_id == background_job_id,
            CollectionJob.status == "running",
        )
        .values(status="failed", finished_at=utc_now(), error_summary=reason)
        .returning(CollectionJob.id)
    )
    return len(res.all())
