"""Integration tests for Alembic migrations and pgvector extension lifecycle."""

from __future__ import annotations

import asyncio

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import build_alembic_config

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_pgvector_extension_and_downgrade_upgrade_cycle(
    db_engine: AsyncEngine,
    migrated_db_url: str,
) -> None:
    async with db_engine.connect() as conn:
        ext = await conn.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'"))
        assert ext.scalar_one() == "vector"

        tz = await conn.execute(text("SHOW timezone"))
        assert tz.scalar_one().upper() == "UTC"

    cfg = build_alembic_config(migrated_db_url)
    await asyncio.to_thread(command.downgrade, cfg, "base")

    # Verify pgvector extension is preserved across downgrade (non-destructive)
    async with db_engine.connect() as conn:
        ext_after = await conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        assert ext_after.scalar_one() == "vector"

    await asyncio.to_thread(command.upgrade, cfg, "head")
