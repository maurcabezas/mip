"""Integration tests for Phase 6.1.2 Niche Discovery persistence, worker, and API."""

from __future__ import annotations

import asyncio

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.analytics.service import run_semantic_clustering, run_topic_analytics
from mip.api.app import create_app
from mip.config.settings import Settings
from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.sample_seed import SampleSeedProvider
from mip.worker.main import process_one_job


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_1_2_migration_worker_and_niches_api(
    session_factory: async_sessionmaker[AsyncSession],
    migrated_db_url: str,
) -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", migrated_db_url)
    await asyncio.to_thread(command.downgrade, cfg, "0005_ai_intelligence_reports")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    registry = build_provider_registry(settings)

    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await run_topic_analytics(session, settings=settings, window_code="24m")
        await run_semantic_clustering(session, settings=settings)
        await session.commit()

    app = create_app(settings)
    app.state.session_factory = session_factory

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        enq = await client.post("/api/v1/niches/discover", json={"window_code": "24m"})
        assert enq.status_code == 202
        run_id = enq.json()["run_id"]

        processed = await process_one_job(
            session_factory, registry, worker_id="w-niche", settings=settings
        )
        assert processed is True

        run_detail = (await client.get(f"/api/v1/niches/runs/{run_id}")).json()
        assert run_detail["status"] == "succeeded"
        assert run_detail["candidate_count"] >= 2

        niches = (await client.get(f"/api/v1/niches?run_id={run_id}")).json()
        assert len(niches) == run_detail["candidate_count"]
        assert any("botanical" in n["title"] and n["breadth_count"] == 3 for n in niches)
        assert all(n["data_origin"] == "synthetic_only" for n in niches)

        nid = niches[0]["id"]
        detail = (await client.get(f"/api/v1/niches/{nid}")).json()
        assert len(detail["members"]) >= 1
        assert len(detail["evidence_observation_ids"]) >= 1
