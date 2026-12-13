"""Unit tests for Phase 5.4 AI Intelligence API and approval transitions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.api.dependencies import get_db_session
from mip.config.settings import Settings
from mip.storage.intelligence_repo import ApprovalTransitionError


@pytest.mark.asyncio
async def test_intelligence_endpoints_require_auth() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    iid = uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/api/v1/intelligence", json={})).status_code == 401
        assert (await client.get("/api/v1/intelligence")).status_code == 401
        assert (await client.get(f"/api/v1/intelligence/{iid}")).status_code == 401
        assert (await client.post(f"/api/v1/intelligence/{iid}/approve")).status_code == 401
        assert (await client.post(f"/api/v1/intelligence/{iid}/reject")).status_code == 401


@pytest.mark.asyncio
async def test_intelligence_request_disabled_missing_and_accepted() -> None:
    settings_off = Settings(_env_file=None, MIP_AUTH_MODE="none", MIP_LLM_PROVIDER="none")
    app_off = create_app(settings_off)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app_off.dependency_overrides[get_db_session] = override_db
    srid = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app_off), base_url="http://test") as client:
        with patch(
            "mip.api.routes.intelligence.get_market_report_by_id", new=AsyncMock(return_value=None)
        ):
            assert (
                await client.post("/api/v1/intelligence", json={"source_report_id": str(srid)})
            ).status_code == 404

        with patch(
            "mip.api.routes.intelligence.get_market_report_by_id",
            new=AsyncMock(return_value=SimpleNamespace(id=srid)),
        ):
            res_503 = await client.post(
                "/api/v1/intelligence", json={"source_report_id": str(srid)}
            )
            assert res_503.status_code == 503

    settings_on = Settings(_env_file=None, MIP_AUTH_MODE="none", MIP_LLM_PROVIDER="ollama")
    app_on = create_app(settings_on)
    app_on.dependency_overrides[get_db_session] = override_db
    iid = uuid.uuid4()
    jid = uuid.uuid4()
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    rec = SimpleNamespace(
        id=iid,
        source_report_id=srid,
        background_job_id=jid,
        provider="ollama",
        model_name=None,
        prompt_version="v1.0",
        status="pending",
        grounding_status="not_run",
        grounding_passed=False,
        grounding_issues_json=[],
        verification_history_json=[],
        intelligence_json=None,
        token_usage_json=None,
        latency_ms=None,
        error_message=None,
        approval_status="pending",
        approved_by=None,
        approved_at=None,
        created_at=now,
        updated_at=now,
    )

    with (
        patch(
            "mip.api.routes.intelligence.get_market_report_by_id",
            new=AsyncMock(return_value=SimpleNamespace(id=srid)),
        ),
        patch(
            "mip.api.routes.intelligence.create_ai_intelligence_report",
            new=AsyncMock(return_value=rec),
        ),
        patch(
            "mip.api.routes.intelligence.enqueue_job",
            new=AsyncMock(return_value=SimpleNamespace(id=jid)),
        ),
        patch(
            "mip.api.routes.intelligence.list_ai_intelligence_reports",
            new=AsyncMock(return_value=[rec]),
        ),
        patch(
            "mip.api.routes.intelligence.get_ai_intelligence_report_by_id",
            new=AsyncMock(return_value=rec),
        ),
        patch(
            "mip.api.routes.intelligence.set_ai_intelligence_approval",
            new=AsyncMock(side_effect=ApprovalTransitionError("Grounding failed.")),
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app_on), base_url="http://test"
        ) as client:
            res_202 = await client.post(
                "/api/v1/intelligence", json={"source_report_id": str(srid)}
            )
            assert res_202.status_code == 202
            assert res_202.json()["intelligence_id"] == str(iid)
            assert res_202.json()["background_job_id"] == str(jid)

            assert (await client.get("/api/v1/intelligence")).status_code == 200
            assert (await client.get(f"/api/v1/intelligence/{iid}")).status_code == 200
            assert (await client.post(f"/api/v1/intelligence/{iid}/approve")).status_code == 409
