"""Ingestion endpoints: job enqueue, streaming CSV upload, and sample seed."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_app_settings, get_db_session
from mip.api.schemas.ingestion import (
    EnqueueCollectionRequest,
    EnqueueJobResponse,
    IngestionRunResponse,
)
from mip.api.security import require_auth
from mip.config.settings import Settings
from mip.ingestion.service import run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.google_trends_csv import GoogleTrendsCSVProvider
from mip.providers.sample_seed import SampleSeedProvider
from mip.providers.ssrf import SSRFBlockedError, validate_and_resolve_url
from mip.storage.jobs_repo import enqueue_job
from mip.storage.providers_repo import (
    create_collection_job,
    ensure_provider_registered,
    finish_collection_job,
)

router = APIRouter(
    prefix="/api/v1/ingestion",
    tags=["ingestion"],
    dependencies=[Depends(require_auth)],
)


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Stream upload in 64 KiB chunks and abort with 413 before exceeding max_bytes."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"CSV upload exceeds maximum allowed size ({max_bytes} bytes).",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/jobs", response_model=EnqueueJobResponse)
async def enqueue_collection_job(
    body: EnqueueCollectionRequest,
    settings: Settings = Depends(get_app_settings),
    session: AsyncSession = Depends(get_db_session),
) -> EnqueueJobResponse:
    """Enqueue a provider collection job into PostgreSQL background_jobs."""
    if body.feed_urls:
        for url in body.feed_urls:
            try:
                await validate_and_resolve_url(url, allow_http=settings.MIP_ALLOW_HTTP_FEEDS)
            except SSRFBlockedError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

    job = await enqueue_job(
        session,
        job_type="collect_provider",
        payload={
            "provider_code": body.provider_code,
            "request": {
                "keywords": body.keywords,
                "market_code": body.market_code,
                "granularity": body.granularity,
                "params": {"feed_urls": body.feed_urls} if body.feed_urls else {},
            },
        },
        priority=body.priority,
        idempotency_key=body.idempotency_key,
    )
    await session.commit()
    return EnqueueJobResponse(enqueued=job is not None, background_job_id=job.id if job else None)


@router.post("/csv/google-trends", response_model=IngestionRunResponse)
async def upload_google_trends_csv(
    request: Request,
    file: UploadFile = File(...),
    market_code: str = Form(default="GLOBAL"),
    settings: Settings = Depends(get_app_settings),
) -> IngestionRunResponse:
    """Import a Google Trends CSV export with streaming size enforcement."""
    csv_bytes = await _read_upload_bounded(file, settings.MIP_CSV_MAX_UPLOAD_BYTES)
    provider = GoogleTrendsCSVProvider()
    req = CollectionRequest(
        market_code=market_code,
        params={"csv_bytes": csv_bytes, "filename": file.filename or "upload.csv"},
    )
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        db_provider = await ensure_provider_registered(session, provider)
        cjob = await create_collection_job(session, provider_id=db_provider.id)
        await session.commit()
        cjob_id = cjob.id
        db_provider_id = db_provider.id
    try:
        async with session_factory() as session:
            job_id, stats = await run_provider_collection(
                session,
                provider=provider,
                request=req,
                existing_job_id=cjob_id,
                provider_id=db_provider_id,
            )
            await session.commit()
    except Exception as exc:
        async with session_factory() as session:
            await finish_collection_job(
                session,
                job_id=cjob_id,
                status="failed",
                items_raw=0,
                items_norm=0,
                items_quarantined=0,
                error_summary=str(exc)[:1000],
            )
            await session.commit()
        raise
    return IngestionRunResponse(
        collection_job_id=job_id,
        items_raw=stats.items_raw,
        items_norm=stats.items_norm,
        items_skipped=stats.items_skipped,
        items_quarantined=stats.items_quarantined,
    )


@router.post("/seed", response_model=IngestionRunResponse)
async def seed_sample_dataset(
    session: AsyncSession = Depends(get_db_session),
) -> IngestionRunResponse:
    """Idempotently seed the bundled synthetic POD/e-commerce sample dataset."""
    provider = SampleSeedProvider()
    job_id, stats = await run_provider_collection(
        session, provider=provider, request=CollectionRequest()
    )
    await session.commit()
    return IngestionRunResponse(
        collection_job_id=job_id,
        items_raw=stats.items_raw,
        items_norm=stats.items_norm,
        items_skipped=stats.items_skipped,
        items_quarantined=stats.items_quarantined,
    )
