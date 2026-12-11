"""Integration tests for Phase 2 Alembic migration 0002_data_ingestion."""

from __future__ import annotations

import asyncio

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import build_alembic_config

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_phase2_migration_upgrade_downgrade_upgrade(
    db_engine: AsyncEngine,
    migrated_db_url: str,
) -> None:
    async with db_engine.connect() as conn:
        res = await conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        )
        tables = {row[0] for row in res.fetchall()}
        assert {
            "providers",
            "provider_configs",
            "collection_jobs",
            "raw_observations",
            "geographic_markets",
            "keywords",
            "normalized_observations",
            "content_evidence",
            "data_quality_records",
        } <= tables

    cfg = build_alembic_config(migrated_db_url)
    await asyncio.to_thread(command.downgrade, cfg, "0002_data_ingestion")
    async with db_engine.connect() as conn:
        res2 = await conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        )
        tables_at_0002 = {row[0] for row in res2.fetchall()}
        assert "topics" not in tables_at_0002
        assert "topic_keywords" not in tables_at_0002

    await asyncio.to_thread(command.downgrade, cfg, "0001_initial_foundation")
    await asyncio.to_thread(command.upgrade, cfg, "head")
