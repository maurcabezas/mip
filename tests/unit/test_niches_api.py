"""Unit tests for Phase 6.1.2 Niche Discovery API."""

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


@pytest.mark.asyncio
async def test_niches_endpoints_require_auth() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    uid = uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/api/v1/niches/discover", json={})).status_code == 401
        assert (await client.get("/api/v1/niches/runs")).status_code == 401
        assert (await client.get(f"/api/v1/niches/runs/{uid}")).status_code == 401
        assert (await client.get("/api/v1/niches")).status_code == 401
        assert (await client.get(f"/api/v1/niches/{uid}")).status_code == 401


@pytest.mark.asyncio
async def test_niches_validation_404_and_happy_path() -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    app = create_app(settings)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db
    now = datetime(2026, 12, 13, 21, 30, tzinfo=UTC)
    rid = uuid.uuid4()
    jid = uuid.uuid4()
    nid = uuid.uuid4()
    tid = uuid.uuid4()

    run_rec = SimpleNamespace(
        id=rid,
        background_job_id=jid,
        market_code="US",
        window_code="24m",
        status="pending",
        candidate_count=1,
        discovery_version="v1.0",
        scoring_version="v1.0",
        config_json={},
        error_message=None,
        created_at=now,
        completed_at=None,
    )
    cand_rec = SimpleNamespace(
        id=nid,
        run_id=rid,
        slug="botanical-us-sample_seed",
        title="botanical",
        source_cluster_id=None,
        market_code="US",
        provider_code="sample_seed",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
        dominant_classification="Emerging",
        niche_score=78.5,
        confidence="HIGH",
        breadth_count=2,
        coverage_ratio=0.95,
        contains_synthetic_data=True,
        contains_real_data=False,
        data_origin="synthetic_only",
        missing_dimensions_json=["competition"],
        overlapping_niche_slugs_json=[],
        evidence_observation_ids_json=[1, 2],
        insufficient_data_reason=None,
        members=[
            SimpleNamespace(
                topic_id=tid,
                topic_slug="botanical-wall-art",
                topic_title="botanical wall art",
                role="core",
                weight=0.9,
            )
        ],
        created_at=now,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (
            await client.post("/api/v1/niches/discover", json={"window_code": "99y"})
        ).status_code == 422
        assert (await client.get("/api/v1/niches?limit=0")).status_code == 422

        with patch("mip.api.routes.niches.get_discovery_run", new=AsyncMock(return_value=None)):
            assert (await client.get(f"/api/v1/niches/runs/{rid}")).status_code == 404
        with patch(
            "mip.api.routes.niches.get_niche_candidate_by_id", new=AsyncMock(return_value=None)
        ):
            assert (await client.get(f"/api/v1/niches/{nid}")).status_code == 404

        with (
            patch(
                "mip.api.routes.niches.create_discovery_run",
                new=AsyncMock(return_value=run_rec),
            ),
            patch(
                "mip.api.routes.niches.enqueue_job",
                new=AsyncMock(return_value=SimpleNamespace(id=jid)),
            ),
            patch(
                "mip.api.routes.niches.list_discovery_runs", new=AsyncMock(return_value=[run_rec])
            ),
            patch("mip.api.routes.niches.get_discovery_run", new=AsyncMock(return_value=run_rec)),
            patch(
                "mip.api.routes.niches.list_niche_candidates",
                new=AsyncMock(return_value=[cand_rec]),
            ),
            patch(
                "mip.api.routes.niches.get_niche_candidate_by_id",
                new=AsyncMock(return_value=cand_rec),
            ),
        ):
            res_202 = await client.post("/api/v1/niches/discover", json={"window_code": "24m"})
            assert res_202.status_code == 202
            assert res_202.json()["run_id"] == str(rid)
            assert len((await client.get("/api/v1/niches/runs")).json()) == 1
            assert (await client.get(f"/api/v1/niches/runs/{rid}")).status_code == 200
            niches = (await client.get("/api/v1/niches")).json()
            assert len(niches) == 1 and niches[0]["data_origin"] == "synthetic_only"
            assert (await client.get(f"/api/v1/niches/{nid}")).status_code == 200
