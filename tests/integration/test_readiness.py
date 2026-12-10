"""Integration tests for /ready and /api/v1/system/readiness against pgvector."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.config.settings import Settings

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_readiness_endpoints_against_migrated_pgvector(migrated_db_url: str) -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
        DATABASE_URL=migrated_db_url,
    )
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        public_ready = await client.get("/ready")
        detailed_ready = await client.get(
            "/api/v1/system/readiness",
            headers={"Authorization": f"Bearer {'t' * 32}"},
        )

    assert public_ready.status_code == 200
    assert public_ready.json() == {"status": "ready"}
    assert detailed_ready.status_code == 200
    assert detailed_ready.json() == {
        "status": "ready",
        "database": "ok",
        "pgvector": "ok",
        "migrations": "ok",
    }
