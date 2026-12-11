"""Unit tests for Phase 4.3.2 Market Intelligence Reports API & service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from mip.analytics.service import TopicSummary, TopicTimeSeriesResult
from mip.api.app import create_app
from mip.api.dependencies import get_db_session
from mip.config.settings import Settings
from mip.reports.builder import build_market_report
from mip.reports.service import SeriesSelectionError, TopicNotFoundError


@pytest.mark.asyncio
async def test_reports_endpoints_require_auth() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    rid = uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/api/v1/reports", json={})).status_code == 401
        assert (await client.get("/api/v1/reports")).status_code == 401
        assert (await client.get(f"/api/v1/reports/{rid}")).status_code == 401
        assert (await client.get(f"/api/v1/reports/{rid}/export")).status_code == 401


@pytest.mark.asyncio
async def test_reports_validation_and_error_responses() -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    app = create_app(settings)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db
    tid = uuid.uuid4()
    rid = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (
            await client.post("/api/v1/reports", json={"topic_id": str(tid), "window_code": "99y"})
        ).status_code == 422
        assert (await client.get("/api/v1/reports?limit=0")).status_code == 422
        assert (await client.get(f"/api/v1/reports/{rid}/export?format=pdf")).status_code == 422

        with patch(
            "mip.api.routes.reports.generate_and_persist_report",
            new=AsyncMock(side_effect=TopicNotFoundError("Topic not found.")),
        ):
            res_404 = await client.post(
                "/api/v1/reports", json={"topic_id": str(tid), "window_code": "24m"}
            )
            assert res_404.status_code == 404

        with patch(
            "mip.api.routes.reports.generate_and_persist_report",
            new=AsyncMock(side_effect=SeriesSelectionError("Incompatible series.")),
        ):
            res_422 = await client.post(
                "/api/v1/reports",
                json={"topic_id": str(tid), "window_code": "24m", "provider_code": "bogus"},
            )
            assert res_422.status_code == 422

        with patch(
            "mip.api.routes.reports.get_market_report_by_id",
            new=AsyncMock(return_value=None),
        ):
            assert (await client.get(f"/api/v1/reports/{rid}")).status_code == 404
            assert (await client.get(f"/api/v1/reports/{rid}/export")).status_code == 404


@pytest.mark.asyncio
async def test_reports_happy_path_create_list_get_and_export() -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    app = create_app(settings)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db

    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    tid = uuid.uuid4()
    rid = uuid.uuid4()
    report = build_market_report(
        timeseries=TopicTimeSeriesResult(
            topic=TopicSummary(
                id=tid,
                slug="botanical-wall-art",
                title="botanical wall art",
                description=None,
                status="active",
                created_at=now,
            ),
            requested_window="24m",
            available_series=[],
        ),
        generated_at=now,
    )
    record = SimpleNamespace(
        id=rid,
        topic_id=tid,
        market_code="US",
        window_code="24m",
        report_schema_version=report.report_schema_version,
        analytics_version=report.analytics_version,
        scoring_formula_version=report.scoring_formula_version,
        config_version=report.config_version,
        is_synthetic=False,
        created_at=now,
        report_json=report.model_dump(mode="json"),
    )

    with (
        patch(
            "mip.api.routes.reports.generate_and_persist_report",
            new=AsyncMock(return_value=(record, report)),
        ),
        patch(
            "mip.api.routes.reports.list_market_reports",
            new=AsyncMock(return_value=[record]),
        ),
        patch(
            "mip.api.routes.reports.get_market_report_by_id",
            new=AsyncMock(return_value=record),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                "/api/v1/reports", json={"topic_id": str(tid), "window_code": "24m"}
            )
            assert created.status_code == 201
            assert created.json()["report_id"] == str(rid)

            listed = await client.get(f"/api/v1/reports?topic_id={tid}&limit=10&offset=0")
            assert listed.status_code == 200
            assert len(listed.json()) == 1

            fetched = await client.get(f"/api/v1/reports/{rid}")
            assert fetched.status_code == 200
            assert fetched.json()["report"]["topic_slug"] == "botanical-wall-art"

            md_res = await client.get(f"/api/v1/reports/{rid}/export?format=markdown")
            assert md_res.status_code == 200
            assert "text/markdown" in md_res.headers["content-type"]
            assert ".md" in md_res.headers["content-disposition"]
            assert "# Market Intelligence Report: botanical wall art" in md_res.text

            json_res = await client.get(f"/api/v1/reports/{rid}/export?format=json")
            assert json_res.status_code == 200
            assert json_res.headers["content-type"] == "application/json"
            assert ".json" in json_res.headers["content-disposition"]
