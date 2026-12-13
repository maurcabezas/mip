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
from mip.genai.providers import build_llm_provider
from mip.genai.workflow import WorkflowInput, run_intelligence_workflow
from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.niches.discovery import NicheScoringConfig, discover_niches
from mip.niches.service import load_discovery_inputs
from mip.observability.logging import configure_logging, get_logger
from mip.providers.base import CollectionRequest
from mip.providers.registry import ProviderRegistry
from mip.reports.models import MarketReport
from mip.storage.base import utc_now
from mip.storage.intelligence_repo import (
    get_ai_intelligence_report_by_id,
    update_ai_intelligence_execution,
)
from mip.storage.jobs_repo import (
    claim_next_job,
    complete_job,
    fail_or_retry_job,
    reap_expired_leases,
)
from mip.storage.models.jobs import BackgroundJob, JobStatus
from mip.storage.niches_repo import (
    get_discovery_run,
    mark_discovery_run_failed,
    save_discovery_results,
)
from mip.storage.providers_repo import (
    create_collection_job,
    ensure_provider_registered,
    fail_orphaned_collection_jobs,
    finish_collection_job,
)
from mip.storage.reports_repo import get_market_report_by_id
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
        elif job_type == "run_ai_intelligence":
            intel_id = uuid.UUID(str(payload["intelligence_id"]))
            async with session_factory() as session:
                intel_rec = await get_ai_intelligence_report_by_id(session, intel_id)
                if intel_rec is None:
                    raise ValueError(f"AIIntelligenceReportRecord not found: {intel_id}")
                if intel_rec.status in ("succeeded", "needs_review"):
                    await complete_job(session, job_id=job_id)
                    await session.commit()
                    return True
                report_rec = await get_market_report_by_id(session, intel_rec.source_report_id)
                if report_rec is None:
                    raise ValueError(
                        f"Source MarketReportRecord not found: {intel_rec.source_report_id}"
                    )
                market_report = MarketReport.model_validate(report_rec.report_json)
                prompt_version = intel_rec.prompt_version
                await update_ai_intelligence_execution(
                    session, intelligence_id=intel_id, status="running"
                )
                await session.commit()

            # Execute LLM workflow outside any open database transaction.
            llm_provider = build_llm_provider(settings or get_settings())
            wf_res = await run_intelligence_workflow(
                WorkflowInput(
                    report=market_report,
                    source_report_id=report_rec.id,
                    prompt_version=prompt_version,
                ),
                provider=llm_provider,
            )
            g_status = (
                "not_run"
                if wf_res.verification is None
                else ("passed" if wf_res.verification.passed else "failed")
            )
            g_passed = bool(wf_res.verification and wf_res.verification.passed)
            g_issues = wf_res.verification.summary_reasons if wf_res.verification else []
            v_hist = [a.model_dump(mode="json") for a in wf_res.attempts]
            intel_json = wf_res.output.model_dump(mode="json") if wf_res.output else None
            tok_json = (
                {"input_tokens": wf_res.input_tokens, "output_tokens": wf_res.output_tokens}
                if (wf_res.input_tokens is not None or wf_res.output_tokens is not None)
                else None
            )

            async with session_factory() as session:
                await update_ai_intelligence_execution(
                    session,
                    intelligence_id=intel_id,
                    status=wf_res.status,
                    model_name=wf_res.model_name,
                    grounding_status=g_status,
                    grounding_passed=g_passed,
                    grounding_issues_json=g_issues,
                    verification_history_json=v_hist,
                    intelligence_json=intel_json,
                    token_usage_json=tok_json,
                    latency_ms=wf_res.latency_ms,
                    error_message=wf_res.error_message,
                )
                await complete_job(session, job_id=job_id)
                await session.commit()
        elif job_type == "discover_niches":
            run_id = uuid.UUID(str(payload["run_id"]))
            async with session_factory() as session:
                run_rec = await get_discovery_run(session, run_id)
                if run_rec is None:
                    raise ValueError(f"NicheDiscoveryRunRecord not found: {run_id}")
                if run_rec.status == "succeeded":
                    await complete_job(session, job_id=job_id)
                    await session.commit()
                    return True
                run_rec.status = "running"
                market_code = run_rec.market_code
                window_code = run_rec.window_code
                niche_cfg = NicheScoringConfig.model_validate(run_rec.config_json or {})
                signals, clusters, evidence_by_topic = await load_discovery_inputs(
                    session, market_code=market_code, window_code=window_code
                )
                await session.commit()

            discovery_res = discover_niches(signals, clusters, config=niche_cfg)

            async with session_factory() as session:
                await save_discovery_results(
                    session,
                    run_id=run_id,
                    result=discovery_res,
                    evidence_by_topic=evidence_by_topic,
                )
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
            if job_type == "discover_niches" and "run_id" in payload:
                await mark_discovery_run_failed(
                    session,
                    run_id=uuid.UUID(str(payload["run_id"])),
                    error_message=error_msg,
                )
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
