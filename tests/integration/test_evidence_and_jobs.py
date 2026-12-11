"""Integration tests for content_evidence deduplication, sample seed, and job reaping."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.providers.base import (
    BaseProvider,
    CollectionRequest,
    NormalisedObservationRecord,
    NormalisedRecord,
    ProviderCapabilities,
    ProviderHealth,
    RawProviderRecord,
    ValidationResult,
)
from mip.providers.registry import ProviderRegistry
from mip.providers.sample_seed import SampleSeedProvider
from mip.storage.base import utc_now
from mip.storage.jobs_repo import claim_next_job, enqueue_job
from mip.storage.models.evidence import ContentEvidence
from mip.storage.models.jobs import BackgroundJob, JobStatus
from mip.storage.models.observations import NormalizedObservation, RawObservation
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

    assert stats1.items_norm == 153
    assert stats2.items_skipped == 153


@pytest.mark.asyncio
async def test_sample_seed_v1_to_v2_upgrade_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Upgrading from synthetic_sample_v1 to v2 adds history without duplicate topics."""
    from datetime import UTC, datetime

    from mip.providers.base import (
        BaseProvider,
        NormalisedObservationRecord,
        ProviderCapabilities,
        ProviderHealth,
        RawProviderRecord,
        ValidationResult,
    )
    from mip.storage.analytics_repo import ensure_topics_for_all_keywords

    class _V1SampleProvider(BaseProvider):
        code = "sample_seed"
        name = "Bundled Sample Dataset"
        capabilities = ProviderCapabilities(
            supports_historical=True,
            supports_geo=True,
            output_kind="numerical",
            metric_scale="relative_index",
            requires_auth=False,
            tier="manual_import",
            max_lookback_days=365,
        )

        def validate_config(self, config: dict[str, object]) -> ValidationResult:
            return ValidationResult(valid=True)

        async def health_check(self) -> ProviderHealth:
            return ProviderHealth(status="healthy")

        async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
            yield RawProviderRecord(
                external_key="sample_seed:synthetic_sample_v1",
                raw_payload={"dataset_version": "synthetic_sample_v1"},
                payload_hash="v1hash",
                source_metadata={"dataset_version": "synthetic_sample_v1"},
                collected_at=datetime.now(UTC),
            )

        def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
            v1_series = [
                (
                    "botanical wall art",
                    "US",
                    [(7, 64.0), (8, 68.0), (9, 74.0), (10, 79.0), (11, 85.0)],
                ),
                (
                    "minimalist coffee mug",
                    "GLOBAL",
                    [(7, 52.0), (8, 55.0), (9, 58.0), (10, 61.0), (11, 70.0)],
                ),
            ]
            out: list[NormalisedRecord] = []
            for kw, cc, pts in v1_series:
                for month, val in pts:
                    out.append(
                        NormalisedObservationRecord(
                            keyword=kw,
                            language_code="en",
                            country_code=cc,
                            region_code="",
                            metric_name="search_interest_index",
                            metric_scale="relative_index",
                            value=val,
                            granularity="monthly",
                            observed_at=datetime(2026, month, 1, tzinfo=UTC),
                            collected_at=raw.collected_at,
                        )
                    )
            return out

    async with session_factory() as session:
        _, v1_stats = await run_provider_collection(
            session, provider=_V1SampleProvider(), request=CollectionRequest()
        )
        _, v2_stats = await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        topics = await ensure_topics_for_all_keywords(session)
        await session.commit()

    assert v1_stats.items_norm == 10
    assert v2_stats.items_skipped == 10
    assert v2_stats.items_norm == 143
    assert len(topics) == 8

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


class _FlakyProvider(BaseProvider):
    """Test provider that fails mid-batch until a configured attempt number."""

    code = "flaky_test"
    name = "Flaky Test Provider"
    capabilities = ProviderCapabilities(
        supports_historical=False,
        supports_geo=False,
        output_kind="numerical",
        metric_scale="absolute_count",
        requires_auth=False,
        tier="core_public",
    )

    def __init__(self, *, succeed_on_call: int) -> None:
        self.calls = 0
        self.succeed_on_call = succeed_on_call

    def validate_config(self, config: dict[str, Any]) -> ValidationResult:
        return ValidationResult(valid=True)

    async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        self.calls += 1
        ext_key = f"flaky:{self.calls}"
        yield RawProviderRecord(
            external_key=ext_key,
            raw_payload={"keyword": "flaky test", "value": 42.0},
            payload_hash=hashlib.sha256(ext_key.encode()).hexdigest(),
            source_metadata={"call": self.calls},
            collected_at=utc_now(),
        )
        if self.calls < self.succeed_on_call:
            raise RuntimeError("upstream failure mid-batch")

    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        return [
            NormalisedObservationRecord(
                keyword=str(raw.raw_payload["keyword"]),
                metric_name="test_count",
                metric_scale="absolute_count",
                value=float(raw.raw_payload["value"]),
                granularity="daily",
                observed_at=raw.collected_at,
                collected_at=raw.collected_at,
            )
        ]

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(status="healthy")


@pytest.mark.asyncio
async def test_failed_collection_rolls_back_partial_data_persists_audit_and_retries(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = ProviderRegistry()
    flaky = _FlakyProvider(succeed_on_call=2)
    registry.register(flaky)

    async with session_factory() as session:
        bg = await enqueue_job(
            session,
            job_type="collect_provider",
            payload={"provider_code": "flaky_test", "request": {}},
            max_attempts=2,
        )
        assert bg is not None
        bg_id = bg.id
        await session.commit()

    # Attempt 1 fails mid-batch: Bronze/Silver must roll back, CollectionJob must be durably failed.
    assert await process_one_job(session_factory, registry, worker_id="w1") is True

    async with session_factory() as session:
        bg_row = (
            await session.execute(select(BackgroundJob).where(BackgroundJob.id == bg_id))
        ).scalar_one()
        assert bg_row.status == JobStatus.RETRY_SCHEDULED.value
        assert bg_row.attempts == 1
        assert bg_row.last_error is not None
        assert "upstream failure mid-batch" in bg_row.last_error

        cjobs = (
            (
                await session.execute(
                    select(CollectionJob)
                    .where(CollectionJob.background_job_id == bg_id)
                    .order_by(CollectionJob.attempt_number)
                )
            )
            .scalars()
            .all()
        )
        assert len(cjobs) == 1
        assert cjobs[0].attempt_number == 1
        assert cjobs[0].status == "failed"
        assert cjobs[0].finished_at is not None
        assert cjobs[0].items_raw == 0
        assert cjobs[0].items_norm == 0
        assert cjobs[0].error_summary is not None
        assert "upstream failure mid-batch" in cjobs[0].error_summary

        assert (await session.execute(select(func.count(RawObservation.id)))).scalar_one() == 0
        assert (
            await session.execute(select(func.count(NormalizedObservation.id)))
        ).scalar_one() == 0

        # Make retry immediately eligible.
        bg_row.scheduled_for = utc_now() - timedelta(seconds=1)
        await session.commit()

    # Attempt 2 succeeds: both CollectionJob attempts are preserved, data persisted once.
    assert await process_one_job(session_factory, registry, worker_id="w1") is True

    async with session_factory() as session:
        bg_row = (
            await session.execute(select(BackgroundJob).where(BackgroundJob.id == bg_id))
        ).scalar_one()
        assert bg_row.status == "succeeded"
        assert bg_row.attempts == 2

        cjobs = (
            (
                await session.execute(
                    select(CollectionJob)
                    .where(CollectionJob.background_job_id == bg_id)
                    .order_by(CollectionJob.attempt_number)
                )
            )
            .scalars()
            .all()
        )
        assert [(c.attempt_number, c.status, c.items_norm) for c in cjobs] == [
            (1, "failed", 0),
            (2, "succeeded", 1),
        ]
        assert (await session.execute(select(func.count(RawObservation.id)))).scalar_one() == 1
        assert (
            await session.execute(select(func.count(NormalizedObservation.id)))
        ).scalar_one() == 1

    # Exhausted retries -> dead_letter with durable failed CollectionJob.
    dead_registry = ProviderRegistry()
    dead_registry.register(_FlakyProvider(succeed_on_call=99))
    async with session_factory() as session:
        bg2 = await enqueue_job(
            session,
            job_type="collect_provider",
            payload={"provider_code": "flaky_test", "request": {}},
            max_attempts=1,
        )
        assert bg2 is not None
        bg2_id = bg2.id
        await session.commit()

    assert await process_one_job(session_factory, dead_registry, worker_id="w1") is True

    async with session_factory() as session:
        bg2_row = (
            await session.execute(select(BackgroundJob).where(BackgroundJob.id == bg2_id))
        ).scalar_one()
        assert bg2_row.status == "dead_letter"
        cj2 = (
            await session.execute(
                select(CollectionJob).where(CollectionJob.background_job_id == bg2_id)
            )
        ).scalar_one()
        assert cj2.status == "failed"
