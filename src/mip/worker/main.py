"""Worker entrypoint with DB heartbeat, FOR UPDATE SKIP LOCKED job dispatch, and shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import time
import uuid
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from mip.analytics.service import run_semantic_clustering, run_topic_analytics
from mip.config.settings import Settings, get_settings
from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.observability.logging import configure_logging, get_logger
from mip.providers.base import CollectionRequest
from mip.providers.registry import ProviderRegistry
from mip.storage.base import utc_now
from mip.storage.jobs_repo import (
    claim_next_job,
    complete_job,
    fail_or_retry_job,
    reap_expired_leases,
)
from mip.storage.models.jobs import BackgroundJob, JobStatus
from mip.storage.providers_repo import (
    create_collection_job,
    ensure_provider_registered,
    fail_orphaned_collection_jobs,
    finish_collection_job,
)
from mip.storage.session import create_engine, create_session_factory

logger = get_logger(__name__)
MAX_JOBS_PER_HEARTBEAT_CYCLE = 20


def write_heartbeat(path: str, timestamp: float | None = None) -> None:
    """Atomically write the UTC epoch heartbeat timestamp with 0600 permissions."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError(f"Refusing to write heartbeat to symlink: {path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".tmp")
    if tmp_path.is_symlink():
        raise ValueError(f"Refusing to write heartbeat temp file to symlink: {tmp_path}")
    ts = time.time() if timestamp is None else timestamp
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_path, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{ts:.3f}\n")
    except Exception:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.replace(tmp_path, target)


def remove_heartbeat(path: str) -> None:
    """Remove heartbeat file on clean shutdown (refuses symlinks)."""
    target = Path(path)
    if target.is_symlink():
        return
    with contextlib.suppress(FileNotFoundError):
        target.unlink()


async def ping_database(engine: AsyncEngine) -> bool:
    """Return True if PostgreSQL responds to SELECT 1."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("worker_db_ping_failed", exc_type=type(exc).__name__)
        return False


async def process_one_job(
    session_factory: async_sessionmaker[AsyncSession],
    registry: ProviderRegistry,
    *,
    worker_id: str,
    settings: Settings | None = None,
) -> bool:
    """Claim and execute one background_job; returns True if a job was processed."""
    async with session_factory() as session:
        job = await claim_next_job(session, worker_id=worker_id)
        if job is None:
            await session.rollback()
            return False
        await session.commit()
        job_id = job.id
        job_type = job.job_type
        payload = dict(job.payload_json)
        attempt_number = job.attempts

    cjob_id: uuid.UUID | None = None
    try:
        if job_type in ("collect_provider", "seed_sample_data"):
            provider_code = (
                "sample_seed" if job_type == "seed_sample_data" else str(payload["provider_code"])
            )
            provider = registry.get(provider_code)
            if provider is None:
                raise ValueError(f"Unknown provider: {provider_code}")
            req = CollectionRequest.model_validate(payload.get("request", {}))
            async with session_factory() as session:
                db_provider = await ensure_provider_registered(session, provider)
                cjob = await create_collection_job(
                    session,
                    provider_id=db_provider.id,
                    background_job_id=job_id,
                    attempt_number=attempt_number,
                )
                await session.commit()
                cjob_id = cjob.id
                db_provider_id = db_provider.id
            async with session_factory() as session:
                await run_provider_collection(
                    session,
                    provider=provider,
                    request=req,
                    background_job_id=job_id,
                    attempt_number=attempt_number,
                    existing_job_id=cjob_id,
                    provider_id=db_provider_id,
                )
                await complete_job(session, job_id=job_id)
                await session.commit()
        elif job_type == "run_analytics":
            cfg = settings or get_settings()
            raw_ids = payload.get("topic_ids") or []
            topic_ids = [uuid.UUID(str(x)) for x in raw_ids] or None
            async with session_factory() as session:
                await run_topic_analytics(
                    session,
                    settings=cfg,
                    topic_ids=topic_ids,
                    market_code=payload.get("market_code"),
                    window_code=str(payload.get("window_code", "12m")),
                )
                await complete_job(session, job_id=job_id)
                await session.commit()
        elif job_type == "run_clustering":
            cfg = settings or get_settings()
            async with session_factory() as session:
                await run_semantic_clustering(session, settings=cfg)
                await complete_job(session, job_id=job_id)
                await session.commit()
        else:
            raise ValueError(f"Unsupported background job_type: {job_type}")
    except Exception as exc:  # noqa: BLE001
        error_msg = str(exc)[:1000]
        logger.error("worker_job_failed", job_id=str(job_id), error=error_msg)
        async with session_factory() as session:
            if cjob_id is not None:
                await finish_collection_job(
                    session,
                    job_id=cjob_id,
                    status="failed",
                    items_raw=0,
                    items_norm=0,
                    items_quarantined=0,
                    error_summary=error_msg,
                )
            await fail_or_retry_job(session, job_id=job_id, error_message=error_msg)
            await session.commit()
    return True


async def reap_stale_jobs_and_collections(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Reclaim expired background_job leases and fail orphaned collection_jobs."""
    now = utc_now()
    async with session_factory() as session:
        expired_res = await session.execute(
            select(BackgroundJob.id).where(
                BackgroundJob.status == JobStatus.RUNNING.value,
                BackgroundJob.lease_expires_at < now,
            )
        )
        expired_ids = list(expired_res.scalars().all())
        reaped = await reap_expired_leases(session, now=now)
        for bg_id in expired_ids:
            await fail_orphaned_collection_jobs(session, background_job_id=bg_id)
        await session.commit()
        return reaped


async def run_worker(settings: Settings, stop_event: asyncio.Event | None = None) -> None:
    """Run the Phase 2 worker heartbeat and job-dispatch loop until stop_event is set."""
    configure_logging(log_level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
    shutdown_event = stop_event or asyncio.Event()
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    registry = build_provider_registry(settings)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

    logger.info("worker_started", heartbeat_path=settings.MIP_WORKER_HEARTBEAT_PATH)
    try:
        while not shutdown_event.is_set():
            if await ping_database(engine):
                write_heartbeat(settings.MIP_WORKER_HEARTBEAT_PATH)
                await reap_stale_jobs_and_collections(session_factory)
                for _ in range(MAX_JOBS_PER_HEARTBEAT_CYCLE):
                    if shutdown_event.is_set():
                        break
                    processed = await process_one_job(
                        session_factory, registry, worker_id=worker_id, settings=settings
                    )
                    if not processed:
                        break
                    write_heartbeat(settings.MIP_WORKER_HEARTBEAT_PATH)
            try:
                await asyncio.wait_for(
                    shutdown_event.wait(),
                    timeout=float(settings.MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS),
                )
            except TimeoutError:
                continue
    finally:
        remove_heartbeat(settings.MIP_WORKER_HEARTBEAT_PATH)
        await asyncio.wait_for(
            engine.dispose(),
            timeout=float(settings.MIP_WORKER_SHUTDOWN_TIMEOUT_SECONDS),
        )
        logger.info("worker_stopped")


def main() -> None:
    """CLI entrypoint for mip-worker."""
    settings = get_settings()
    asyncio.run(run_worker(settings))


if __name__ == "__main__":
    main()
