"""Orchestrates provider collection runs, Bronze/Silver persistence, and job tracking."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mip.config.settings import Settings
from mip.normalisation.pipeline import BatchIngestStats, process_raw_record
from mip.providers.base import BaseProvider, CollectionRequest
from mip.providers.google_trends_csv import GoogleTrendsCSVProvider
from mip.providers.registry import ProviderRegistry
from mip.providers.rss import PublicRSSProvider
from mip.providers.sample_seed import SampleSeedProvider
from mip.providers.wikimedia import WikimediaPageviewsProvider
from mip.storage.providers_repo import (
    create_collection_job,
    ensure_provider_registered,
    finish_collection_job,
)


def build_provider_registry(settings: Settings) -> ProviderRegistry:
    """Build the default ProviderRegistry with core built-in providers."""
    registry = ProviderRegistry()
    registry.register(WikimediaPageviewsProvider(user_agent=settings.MIP_HTTP_USER_AGENT))
    registry.register(
        PublicRSSProvider(
            user_agent=settings.MIP_HTTP_USER_AGENT,
            allow_http=settings.MIP_ALLOW_HTTP_FEEDS,
            max_bytes=settings.MIP_RSS_MAX_RESPONSE_BYTES,
        )
    )
    registry.register(GoogleTrendsCSVProvider())
    registry.register(SampleSeedProvider())
    if settings.MIP_ENABLE_PROVIDER_PLUGINS:
        registry.load_entry_points()
    return registry


async def run_provider_collection(
    session: AsyncSession,
    *,
    provider: BaseProvider,
    request: CollectionRequest,
    background_job_id: uuid.UUID | None = None,
    attempt_number: int = 1,
    request_metadata: dict[str, Any] | None = None,
    existing_job_id: uuid.UUID | None = None,
    provider_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, BatchIngestStats]:
    """Execute a provider collection run and persist Bronze/Silver records."""
    if existing_job_id is not None:
        job_id = existing_job_id
        resolved_provider_id = (
            provider_id
            if provider_id is not None
            else (await ensure_provider_registered(session, provider)).id
        )
    else:
        db_provider = await ensure_provider_registered(session, provider)
        cjob = await create_collection_job(
            session,
            provider_id=db_provider.id,
            background_job_id=background_job_id,
            attempt_number=attempt_number,
            request_metadata=request_metadata,
        )
        job_id = cjob.id
        resolved_provider_id = db_provider.id
    stats = BatchIngestStats()
    try:
        async for raw_record in provider.collect(request):
            await process_raw_record(
                session,
                provider=provider,
                provider_id=resolved_provider_id,
                job_id=job_id,
                raw_record=raw_record,
                stats=stats,
            )
        status = "partial" if stats.items_quarantined > 0 and stats.items_norm > 0 else "succeeded"
        if stats.items_quarantined > 0 and stats.items_norm == 0 and stats.items_skipped == 0:
            status = "failed"
        await finish_collection_job(
            session,
            job_id=job_id,
            status=status,
            items_raw=stats.items_raw,
            items_norm=stats.items_norm,
            items_quarantined=stats.items_quarantined,
        )
        return job_id, stats
    except Exception as exc:
        if existing_job_id is None:
            await finish_collection_job(
                session,
                job_id=job_id,
                status="failed",
                items_raw=stats.items_raw,
                items_norm=stats.items_norm,
                items_quarantined=stats.items_quarantined,
                error_summary=str(exc)[:1000],
            )
        raise
