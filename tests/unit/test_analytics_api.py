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
        assert (await client.get(f"/api/v1/analytics/topics/{tid}/timeseries")).status_code == 401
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

        missing_ts = await client.get(
            f"/api/v1/analytics/topics/{uuid.uuid4()}/timeseries", headers=headers
        )
        assert missing_ts.status_code == 404

        bad_ts_win = await client.get(
            f"/api/v1/analytics/topics/{uuid.uuid4()}/timeseries?window_code=99y",
            headers=headers,
        )
        assert bad_ts_win.status_code == 422

        bad_ts_scale = await client.get(
            f"/api/v1/analytics/topics/{uuid.uuid4()}/timeseries?metric_scale=bogus",
            headers=headers,
        )
        assert bad_ts_scale.status_code == 422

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


@pytest.mark.asyncio
async def test_topic_timeseries_isolates_providers_and_reports_coverage() -> None:
    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    app = create_app(settings)
    mock_session = AsyncMock()

    async def override_db():  # type: ignore[no-untyped-def]
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db

    now = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)
    tid = uuid.uuid4()
    topic_row = SimpleNamespace(
        id=tid,
        slug="botanical-wall-art",
        title="botanical wall art",
        description=None,
        status="active",
        created_at=now,
    )

    # 12 monthly observations from sample_seed (relative_index), with 1 missing month (month 6)
    seed_rows = [
        (
            SimpleNamespace(
                id=i + 1,
                observed_at=datetime(2026, m, 1, tzinfo=UTC),
                value=float(20 + i * 5),
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
            ),
            "sample_seed",
            "US",
            {"is_synthetic": True},
        )
        for i, m in enumerate([1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12])
    ]
    # 3 monthly observations from wikimedia_pageviews (absolute_count)
    wiki_rows: list[tuple[SimpleNamespace, str, str, dict[str, bool]]] = [
        (
            SimpleNamespace(
                id=100 + i,
                observed_at=datetime(2026, m, 1, tzinfo=UTC),
                value=float(1000 + i * 200),
                metric_name="pageviews",
                metric_scale="absolute_count",
                granularity="monthly",
            ),
            "wikimedia_pageviews",
            "US",
            {},
        )
        for i, m in enumerate([10, 11, 12])
    ]

    with (
        patch("mip.api.routes.analytics.get_topic_by_id", new=AsyncMock(return_value=topic_row)),
        patch(
            "mip.analytics.service.list_topic_timeseries_rows",
            new=AsyncMock(return_value=seed_rows + wiki_rows),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Default selects richest series (sample_seed, 11 pts) and warns on 5y + missing month
            res = await client.get(f"/api/v1/analytics/topics/{tid}/timeseries?window_code=5y")
            assert res.status_code == 200
            body = res.json()
            assert len(body["available_series"]) == 2
            assert body["selected_series"]["provider_code"] == "sample_seed"
            assert body["selected_series"]["is_synthetic"] is True
            assert body["selected_series"]["is_relative_index"] is True
            assert len(body["points"]) == 11
            assert body["metrics"]["missing_points"] == 1
            assert any("shorter than the requested '5y'" in w for w in body["warnings"])
            assert any("missing observation" in w for w in body["warnings"])
            assert any("Multiple compatible series exist" in w for w in body["warnings"])

            # Explicit provider_code & metric_scale selects wikimedia_pageviews without mixing
            wiki_res = await client.get(
                f"/api/v1/analytics/topics/{tid}/timeseries"
                "?provider_code=wikimedia_pageviews&metric_scale=absolute_count"
            )
            assert wiki_res.status_code == 200
            wiki_body = wiki_res.json()
            assert wiki_body["selected_series"]["provider_code"] == "wikimedia_pageviews"
            assert wiki_body["selected_series"]["is_synthetic"] is False
            assert wiki_body["selected_series"]["is_relative_index"] is False
            assert len(wiki_body["points"]) == 3
            assert wiki_body["points"][0]["value"] == 1000.0


def test_analytics_service_imports_cleanly_before_api_app() -> None:
    """Regression test: importing mip.analytics.service before mip.api.app must not cycle."""
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", "import mip.analytics.service; import mip.api.app"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
