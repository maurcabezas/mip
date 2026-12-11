"""Integration tests for Phase 3 migrations, worker analytics, clustering, and API."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from mip.analytics.embeddings import BaseEmbeddingClient
from mip.analytics.service import run_semantic_clustering, run_topic_analytics
from mip.api.app import create_app
from mip.config.settings import Settings
from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.sample_seed import SampleSeedProvider
from mip.storage.analytics_repo import upsert_embeddings
from mip.storage.jobs_repo import enqueue_job
from mip.storage.models.analytics import (
    Embedding,
    OpportunityScore,
    SemanticCluster,
    TrendClassification,
)
from mip.storage.models.jobs import BackgroundJob, JobStatus
from mip.worker.main import process_one_job

pytestmark = pytest.mark.integration
_ALEMBIC_INI = str(Path(__file__).resolve().parents[2] / "alembic.ini")


class _FakeEmbeddingClient(BaseEmbeddingClient):
    provider_name = "local"
    model_name = "fake-384"
    model_version = "v1"
    dimensions = 384

    def __init__(self) -> None:
        self.calls = 0

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls += len(texts)
        return [[1.0] + [0.0] * 383 for _ in texts]


@pytest.mark.asyncio
async def test_analytics_worker_idempotency_embedding_cache_and_api(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    registry = build_provider_registry(settings)

    # 1. Seed sample observations
    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await enqueue_job(
            session,
            job_type="run_analytics",
            payload={"window_code": "12m"},
            idempotency_key="analytics:run:1",
        )
        await enqueue_job(
            session,
            job_type="run_clustering",
            payload={},
            idempotency_key="clustering:run:1",
        )
        await session.commit()

    # 2. Process both jobs via worker
    assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
    assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)

    async with session_factory() as session:
        t_count = (await session.execute(select(func.count(TrendClassification.id)))).scalar_one()
        o_count = (await session.execute(select(func.count(OpportunityScore.id)))).scalar_one()
        assert t_count == 8
        assert o_count == 8
        labels = set(
            (await session.execute(select(TrendClassification.classification))).scalars().all()
        )
        assert {
            "Seasonal",
            "Evergreen",
            "Emerging",
            "Rising",
            "Declining",
            "Event-driven",
            "Unclassified",
        } <= labels
        scored_count = (
            await session.execute(
                select(func.count(OpportunityScore.id)).where(
                    OpportunityScore.total_score.is_not(None)
                )
            )
        ).scalar_one()
        assert scored_count == 7

        # Re-running analytics must remain idempotent (no duplicate rows)
        await enqueue_job(
            session,
            job_type="run_analytics",
            payload={"window_code": "12m"},
            idempotency_key="analytics:run:2",
        )
        await session.commit()

    assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
    async with session_factory() as session:
        assert (
            await session.execute(select(func.count(TrendClassification.id)))
        ).scalar_one() == t_count

        # 3. Verify embedding cache reuse
        fake_client = _FakeEmbeddingClient()
        await run_semantic_clustering(session, settings=settings, embedding_client=fake_client)
        first_calls = fake_client.calls
        assert first_calls >= 1
        await run_semantic_clustering(session, settings=settings, embedding_client=fake_client)
        assert fake_client.calls == first_calls
        assert (await session.execute(select(func.count(Embedding.id)))).scalar_one() == first_calls
        stored_vec = (await session.execute(select(Embedding.vector).limit(1))).scalar_one()
        assert len(stored_vec) == 384

        # Dimension mismatch must be rejected
        with pytest.raises(ValueError, match="dimension|length"):
            await upsert_embeddings(
                session,
                subject_type="topic",
                vectors={uuid.uuid4(): [1.0, 2.0]},
                model_name="fake-384",
                model_version="v1",
                dimensions=384,
            )
        await session.commit()

    # 4. Verify API endpoints return persisted results
    app = create_app(settings)
    app.state.session_factory = session_factory
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        topics_resp = await client.get("/api/v1/analytics/topics")
        assert topics_resp.status_code == 200
        topics = topics_resp.json()
        assert len(topics) >= 1

        tid = uuid.UUID(topics[0]["id"])
        detail_resp = await client.get(f"/api/v1/analytics/topics/{tid}")
        assert detail_resp.status_code == 200
        assert len(detail_resp.json()["trends"]) >= 1

        clusters_resp = await client.get("/api/v1/analytics/clusters")
        assert clusters_resp.status_code == 200
        assert len(clusters_resp.json()) >= 1

        ts_resp = await client.get(f"/api/v1/analytics/topics/{tid}/timeseries?window_code=24m")
        assert ts_resp.status_code == 200
        ts_body = ts_resp.json()
        assert ts_body["selected_series"]["is_synthetic"] is True
        assert ts_body["moving_average_config"]["sma_short_window"] == 3
        assert len(ts_body["points"]) >= 1
        assert ts_body["metrics"] is not None

        jobs_resp = await client.get("/api/v1/analytics/jobs?limit=2&offset=0")
        assert jobs_resp.status_code == 200
        jobs_payload = jobs_resp.json()
        assert len(jobs_payload) == 2
        assert all(j["status"] == "succeeded" for j in jobs_payload)
        anl_only = await client.get("/api/v1/analytics/jobs?job_type=run_analytics&limit=10")
        assert anl_only.status_code == 200
        assert all(j["job_type"] == "run_analytics" for j in anl_only.json())


@pytest.mark.asyncio
async def test_phase3_migration_upgrade_downgrade_upgrade_and_hnsw_index(
    db_engine: AsyncEngine,
    migrated_db_url: str,
) -> None:
    alembic_cfg = Config(_ALEMBIC_INI)
    alembic_cfg.set_main_option("sqlalchemy.url", migrated_db_url)

    await asyncio.to_thread(command.downgrade, alembic_cfg, "0002_data_ingestion")
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    async with db_engine.connect() as conn:
        idx = await conn.execute(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE tablename = 'embeddings' AND indexname = 'ix_embeddings_vector_384_hnsw'"
            )
        )
        assert idx.scalar_one() == "ix_embeddings_vector_384_hnsw"

        with pytest.raises(DBAPIError):
            await conn.execute(
                text(
                    "INSERT INTO embeddings "
                    "(id, subject_type, subject_id, model_name, model_version, dimensions, vector) "
                    "VALUES (:id, 'topic', :sid, 'm', 'v1', 0, '[1.0]')"
                ),
                {"id": uuid.uuid4(), "sid": uuid.uuid4()},
            )
            await conn.commit()


@pytest.mark.asyncio
async def test_concurrent_analytics_clustering_and_job_retry(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    registry = build_provider_registry(settings)

    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await session.commit()

    async def _run_c() -> None:
        async with session_factory() as s:
            await run_semantic_clustering(s, settings=settings)
            await s.commit()

    async def _run_a() -> None:
        async with session_factory() as s:
            await run_topic_analytics(s, settings=settings, window_code="12m")
            await s.commit()

    await asyncio.gather(_run_c(), _run_c(), _run_a(), _run_a())

    async with session_factory() as session:
        current_runs = (
            await session.execute(
                select(func.count(func.distinct(SemanticCluster.run_id))).where(
                    SemanticCluster.is_current.is_(True)
                )
            )
        ).scalar_one()
        assert current_runs == 1

        # Invalid window_code in worker job must transition to dead_letter on max_attempts=1
        bad_job = await enqueue_job(
            session,
            job_type="run_analytics",
            payload={"window_code": "bad_window"},
            max_attempts=1,
        )
        assert bad_job is not None
        bad_id = bad_job.id
        await session.commit()

    assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
    async with session_factory() as session:
        row = (
            await session.execute(select(BackgroundJob).where(BackgroundJob.id == bad_id))
        ).scalar_one()
        assert row.status == JobStatus.DEAD_LETTER.value
        assert row.last_error is not None
