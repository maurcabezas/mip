"""Unit tests for Phase 3 analytics API authentication and validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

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
        assert (await client.get("/api/v1/analytics/jobs")).status_code == 401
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

        assert (
            await client.get("/api/v1/analytics/jobs?limit=0", headers=headers)
        ).status_code == 422
        assert (
            await client.get("/api/v1/analytics/jobs?limit=101", headers=headers)
        ).status_code == 422
        assert (
            await client.get("/api/v1/analytics/jobs?offset=-1", headers=headers)
        ).status_code == 422
        assert (
            await client.get("/api/v1/analytics/jobs?status=bogus", headers=headers)
        ).status_code == 422
        assert (
            await client.get("/api/v1/analytics/jobs?job_type=collect_provider", headers=headers)
        ).status_code == 422


@pytest.mark.asyncio
async def test_analytics_routes_happy_path_serialization() -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    app = create_app(settings)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db

    now = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)
    jid = uuid.uuid4()
    tid = uuid.uuid4()
    mid = uuid.uuid4()
    cid = uuid.uuid4()
    rid = uuid.uuid4()

    job_row = SimpleNamespace(
        id=jid,
        job_type="run_analytics",
        status="succeeded",
        attempts=1,
        last_error=None,
        created_at=now,
        updated_at=now,
    )
    topic_row = SimpleNamespace(
        id=tid,
        slug="botanical-wall-art",
        title="botanical wall art",
        description=None,
        status="active",
        created_at=now,
    )
    trend_row = SimpleNamespace(
        id=uuid.uuid4(),
        topic_id=tid,
        market_id=mid,
        window_code="12m",
        classification="Emerging",
        confidence="MEDIUM",
        analytics_version="v1.0",
        config_version="v1.0",
        metrics_json={"reasons": ["Growth"]},
        computed_at=now,
    )
    opp_row = SimpleNamespace(
        id=uuid.uuid4(),
        topic_id=tid,
        market_id=mid,
        window_code="12m",
        total_score=72.5,
        confidence="MEDIUM",
        formula_version="v1.0",
        config_version="v1.0",
        dimensions_json={"score_band": "promising"},
        missing_dimensions=["competition"],
        computed_at=now,
    )
    cluster_row = SimpleNamespace(
        id=cid,
        run_id=rid,
        label="botanical wall art",
        algorithm="agglomerative_lexical",
        algorithm_version="v1.0",
        config_json={"similarity_threshold": 0.45},
        coherence_score=1.0,
        member_count=1,
        created_at=now,
    )
    member_row = SimpleNamespace(
        subject_type="topic",
        subject_id=tid,
        distance_to_centroid=0.0,
        membership_prob=1.0,
    )
    single_res = MagicMock()
    single_res.scalar_one_or_none.return_value = job_row
    mock_session.execute.return_value = single_res

    with (
        patch("mip.api.routes.analytics.enqueue_job", new=AsyncMock(return_value=job_row)),
        patch(
            "mip.api.routes.analytics.list_background_jobs",
            new=AsyncMock(return_value=[job_row]),
        ) as mock_list_jobs,
        patch("mip.api.routes.analytics.list_topics", new=AsyncMock(return_value=[topic_row])),
        patch("mip.api.routes.analytics.get_topic_by_id", new=AsyncMock(return_value=topic_row)),
        patch(
            "mip.api.routes.analytics.list_trend_classifications",
            new=AsyncMock(return_value=[trend_row]),
        ),
        patch(
            "mip.api.routes.analytics.list_opportunity_scores",
            new=AsyncMock(return_value=[opp_row]),
        ),
        patch(
            "mip.api.routes.analytics.list_current_clusters",
            new=AsyncMock(return_value=[(cluster_row, [member_row])]),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            post_res = await client.post(
                "/api/v1/analytics/jobs", json={"job_type": "run_analytics"}
            )
            assert post_res.status_code == 202 and post_res.json()["background_job_id"] == str(jid)

            list_res = await client.get(
                "/api/v1/analytics/jobs?job_type=run_analytics&status=succeeded&limit=10&offset=5"
            )
            assert list_res.status_code == 200
            assert list_res.json()[0]["job_id"] == str(jid)
            mock_list_jobs.assert_awaited_once_with(
                mock_session,
                job_types=("run_analytics",),
                status="succeeded",
                limit=10,
                offset=5,
            )

            assert (await client.get(f"/api/v1/analytics/jobs/{jid}")).status_code == 200
            assert (await client.get("/api/v1/analytics/topics")).status_code == 200
            detail = await client.get(f"/api/v1/analytics/topics/{tid}")
            assert (
                detail.status_code == 200
                and detail.json()["opportunities"][0]["total_score"] == 72.5
            )
            assert (await client.get("/api/v1/analytics/trends")).status_code == 200
            assert (await client.get("/api/v1/analytics/opportunities")).status_code == 200
            assert (await client.get("/api/v1/analytics/clusters")).status_code == 200
