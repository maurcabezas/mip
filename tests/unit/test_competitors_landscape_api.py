"""Unit tests for Phase 6.3.4.2 Landscape Snapshot service and API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mip.api.dependencies import get_db_session
from mip.api.routes.competitors import router as competitors_router
from mip.api.security import AuthContext, require_auth
from mip.competitors.landscape import LandscapeScope, build_landscape_snapshot
from mip.competitors.service import (
    MAX_LANDSCAPE_COMPETITORS,
    create_and_persist_landscape_snapshot,
)
from mip.storage.models.competitors import CompetitiveLandscapeSnapshotRecord

_NOW = datetime(2026, 12, 19, 14, 0, tzinfo=UTC)


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(competitors_router)
    app.dependency_overrides[require_auth] = lambda: AuthContext(actor="tester", auth_mode="token")

    async def _fake_session() -> AsyncMock:  # type: ignore[misc]
        yield AsyncMock()

    app.dependency_overrides[get_db_session] = _fake_session
    return app


@pytest.mark.asyncio
async def test_service_invalid_window_and_limit() -> None:
    session = AsyncMock()
    with pytest.raises(ValueError, match="observed_after"):
        await create_and_persist_landscape_snapshot(
            session,
            observed_after=datetime(2026, 12, 20, tzinfo=UTC),
            observed_before=datetime(2026, 12, 10, tzinfo=UTC),
        )

    too_many = [uuid.uuid4() for _ in range(MAX_LANDSCAPE_COMPETITORS + 1)]
    with pytest.raises(ValueError, match="Too many competitors"):
        await create_and_persist_landscape_snapshot(session, competitor_ids=too_many)


def test_landscape_api_routes() -> None:
    app = _build_app()
    client = TestClient(app)

    snap = build_landscape_snapshot([], scope=LandscapeScope(), generated_at=_NOW)
    rec = CompetitiveLandscapeSnapshotRecord(
        id=uuid.uuid4(),
        snapshot_version=snap.snapshot_version,
        platform_code=None,
        category=None,
        confidence="INSUFFICIENT",
        data_origin="real_only",
        contains_synthetic_data=False,
        contains_real_data=False,
        competitor_count=0,
        observation_count=0,
        result_checksum_sha256="a" * 64,
        scope_json=snap.scope.model_dump(mode="json"),
        source_competitor_ids_json=[],
        source_observation_ids_json=[],
        source_import_ids_json=[],
        result_json=snap.model_dump(mode="json"),
        created_by="tester",
        created_at=_NOW,
    )

    with patch(
        "mip.api.routes.competitors.create_and_persist_landscape_snapshot",
        new=AsyncMock(return_value=rec),
    ):
        resp = client.post("/api/v1/competitors/landscapes", json={})
    assert resp.status_code == 201
    assert resp.json()["confidence"] == "INSUFFICIENT"
    assert resp.json()["created_by"] == "tester"

    with patch(
        "mip.api.routes.competitors.list_landscape_snapshots",
        new=AsyncMock(return_value=[rec]),
    ):
        resp_list = client.get("/api/v1/competitors/landscapes")
    assert resp_list.status_code == 200
    assert len(resp_list.json()) == 1

    with patch(
        "mip.api.routes.competitors.get_landscape_snapshot",
        new=AsyncMock(return_value=None),
    ):
        resp_404 = client.get(f"/api/v1/competitors/landscapes/{uuid.uuid4()}")
    assert resp_404.status_code == 404
