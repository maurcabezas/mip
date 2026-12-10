"""Unit tests for /health, opaque /ready, and authenticated /api/v1/system/readiness."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.config.settings import Settings


def _mock_session_factory(
    *,
    has_vector: bool,
    has_alembic_table: bool,
    alembic_version: str | None,
) -> MagicMock:
    @asynccontextmanager
    async def _ctx() -> AsyncIterator[AsyncMock]:
        session = AsyncMock()
        results = []

        res_ping = MagicMock()
        results.append(res_ping)

        res_vec = MagicMock()
        res_vec.scalar_one_or_none.return_value = 1 if has_vector else None
        results.append(res_vec)

        res_mig_exists = MagicMock()
        res_mig_exists.scalar_one_or_none.return_value = has_alembic_table
        results.append(res_mig_exists)

        if has_alembic_table:
            res_ver = MagicMock()
            res_ver.scalar_one_or_none.return_value = alembic_version
            results.append(res_ver)

        session.execute.side_effect = results
        yield session

    return MagicMock(side_effect=_ctx)


@pytest.mark.asyncio
async def test_readiness_transitions_ready_missing_vector_and_pending_migrations() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    headers = {"Authorization": f"Bearer {'t' * 32}"}

    app.state.session_factory = _mock_session_factory(
        has_vector=True, has_alembic_table=True, alembic_version="0001_initial_foundation"
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ready_pub = await client.get("/ready")
        ready_priv = await client.get("/api/v1/system/readiness", headers=headers)
    assert ready_pub.status_code == 200
    assert ready_pub.json() == {"status": "ready"}
    assert ready_priv.json() == {
        "status": "ready",
        "database": "ok",
        "pgvector": "ok",
        "migrations": "ok",
    }

    app.state.session_factory = _mock_session_factory(
        has_vector=False, has_alembic_table=False, alembic_version=None
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        degraded_pub = await client.get("/ready")
        degraded_priv = await client.get("/api/v1/system/readiness", headers=headers)
    assert degraded_pub.status_code == 503
    assert degraded_pub.json() == {"status": "unavailable"}
    assert degraded_priv.status_code == 503
    assert degraded_priv.json() == {
        "status": "unavailable",
        "database": "ok",
        "pgvector": "unavailable",
        "migrations": "pending",
    }


@pytest.mark.asyncio
async def test_health_is_minimal_and_ready_is_opaque_when_db_unavailable() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT=59999,
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health_resp = await client.get("/health")
        ready_resp = await client.get("/ready")

    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    assert ready_resp.status_code == 503
    assert ready_resp.json() == {"status": "unavailable"}


@pytest.mark.asyncio
async def test_detailed_readiness_requires_auth_in_token_mode() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT=59999,
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.get("/api/v1/system/readiness")
        auth = await client.get(
            "/api/v1/system/readiness",
            headers={"Authorization": f"Bearer {'t' * 32}"},
        )
    assert unauth.status_code == 401
    assert auth.status_code == 503
    assert auth.json()["database"] == "unavailable"
