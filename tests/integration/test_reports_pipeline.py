"""Integration tests for Phase 4.3.2 MarketReport persistence, immutability, and API."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.analytics.service import run_semantic_clustering, run_topic_analytics
from mip.api.app import create_app
from mip.config.settings import Settings
from mip.ingestion.service import run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.sample_seed import SampleSeedProvider


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase4_3_2_migration_and_report_lifecycle(
    session_factory: async_sessionmaker[AsyncSession],
    migrated_db_url: str,
) -> None:
    # 1. Verify reversible migration 0004_market_reports
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", migrated_db_url)
    await asyncio.to_thread(command.downgrade, cfg, "0003_analytics_and_intelligence")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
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
        topics_resp = await client.get("/api/v1/analytics/topics")
        assert topics_resp.status_code == 200
        topics = topics_resp.json()
        assert len(topics) >= 1
        tid = topics[0]["id"]

        # 2. Generate first immutable report snapshot
        r1 = await client.post(
            "/api/v1/reports",
            json={"topic_id": tid, "window_code": "24m"},
        )
        assert r1.status_code == 201
        r1_id = r1.json()["report_id"]
        assert r1.json()["is_synthetic"] is True

        # 3. Regenerate creates a new record
        r2 = await client.post(
            "/api/v1/reports",
            json={"topic_id": tid, "window_code": "24m"},
        )
        assert r2.status_code == 201
        r2_id = r2.json()["report_id"]
        assert r2_id != r1_id

        # 4. List newest first
        listed = await client.get(f"/api/v1/reports?topic_id={tid}&limit=10&offset=0")
        assert listed.status_code == 200
        ids = [item["report_id"] for item in listed.json()]
        assert ids[:2] == [r2_id, r1_id]

        # 5. Retrieve and export stored snapshot
        fetched = await client.get(f"/api/v1/reports/{r1_id}")
        assert fetched.status_code == 200
        assert fetched.json()["report"]["topic_id"] == tid

        md_export = await client.get(f"/api/v1/reports/{r1_id}/export?format=markdown")
        assert md_export.status_code == 200
        assert "# Market Intelligence Report:" in md_export.text

        json_export = await client.get(f"/api/v1/reports/{r1_id}/export?format=json")
        assert json_export.status_code == 200
        assert uuid.UUID(json_export.json()["topic_id"]) == uuid.UUID(tid)

    # 6. Verify table exists in PostgreSQL
    async with session_factory() as session:
        count = int(
            (await session.execute(text("SELECT count(*) FROM market_reports"))).scalar_one()
        )
        assert count == 2
