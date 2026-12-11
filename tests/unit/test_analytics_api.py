"""Unit tests for Phase 3 analytics API authentication and validation."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.api.dependencies import get_db_session
from mip.config.settings import Settings


@pytest.mark.asyncio
async def test_analytics_endpoints_require_auth() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    tid = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/api/v1/analytics/jobs", json={})).status_code == 401
        assert (await client.get(f"/api/v1/analytics/jobs/{tid}")).status_code == 401
        assert (await client.get("/api/v1/analytics/topics")).status_code == 401
        assert (await client.get(f"/api/v1/analytics/topics/{tid}")).status_code == 401
        assert (await client.get("/api/v1/analytics/trends")).status_code == 401
        assert (await client.get("/api/v1/analytics/opportunities")).status_code == 401
        assert (await client.get("/api/v1/analytics/clusters")).status_code == 401


@pytest.mark.asyncio
async def test_analytics_endpoints_validation_and_404() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    headers = {"Authorization": f"Bearer {'t' * 32}"}

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session = AsyncMock()
    mock_session.execute.return_value = mock_result

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        bad_win = await client.post(
            "/api/v1/analytics/jobs",
            headers=headers,
            json={"job_type": "run_analytics", "window_code": "99y"},
        )
        assert bad_win.status_code == 422

        bad_cluster = await client.post(
            "/api/v1/analytics/jobs",
            headers=headers,
            json={"job_type": "run_clustering", "topic_ids": [str(uuid.uuid4())]},
        )
        assert bad_cluster.status_code == 422

        missing_job = await client.get(f"/api/v1/analytics/jobs/{uuid.uuid4()}", headers=headers)
        assert missing_job.status_code == 404

        missing_topic = await client.get(
            f"/api/v1/analytics/topics/{uuid.uuid4()}", headers=headers
        )
        assert missing_topic.status_code == 404
