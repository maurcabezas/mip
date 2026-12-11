"""Unit tests for MIPApiClient and headless Streamlit AppTest workflows."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from mip.api.schemas.analytics import AnalyticsJobRequest
from mip.dashboard.api_client import DashboardApiError, DashboardAuthError, MIPApiClient
from mip.dashboard.config import DashboardSettings


class _MockBackend:
    """In-memory MockTransport handler simulating FastAPI endpoints."""

    def __init__(
        self,
        *,
        expected_token: str | None = None,
        fail_jobs_401: bool = False,
        empty_providers: bool = False,
        fail_seed_500: bool = False,
    ) -> None:
        self.expected_token = expected_token
        self.fail_jobs_401 = fail_jobs_401
        self.empty_providers = empty_providers
        self.fail_seed_500 = fail_seed_500
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.jobs: list[dict[str, Any]] = [
            {
                "job_id": str(uuid.uuid4()),
                "job_type": "run_analytics",
                "status": "succeeded",
                "attempts": 1,
                "last_error": None,
                "created_at": datetime(2026, 12, 11, 1, 0, tzinfo=UTC).isoformat(),
                "updated_at": datetime(2026, 12, 11, 1, 0, tzinfo=UTC).isoformat(),
            }
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path, dict(request.url.params)))

        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})

        if self.expected_token is not None:
            auth_header = request.headers.get("Authorization", "")
            if auth_header != f"Bearer {self.expected_token}":
                return httpx.Response(
                    401,
                    json={"error_code": "authentication_failed", "message": "Unauthorized."},
                )

        if path == "/api/v1/auth/verify":
            return httpx.Response(
                200,
                json={"authenticated": True, "auth_mode": "token", "actor": "token-client"},
            )

        if path == "/api/v1/system/readiness":
            return httpx.Response(
                200,
                json={
                    "status": "ready",
                    "database": "ok",
                    "pgvector": "ok",
                    "migrations": "ok",
                },
            )

        if path == "/api/v1/providers":
            if self.empty_providers:
                return httpx.Response(200, json=[])
            return httpx.Response(
                200,
                json=[
                    {
                        "code": "sample_seed",
                        "name": "Bundled Sample Dataset",
                        "tier": "manual_import",
                        "is_enabled": True,
                        "capabilities": {
                            "supports_historical": True,
                            "supports_geo": True,
                            "output_kind": "numerical",
                            "metric_scale": "relative_index",
                            "requires_auth": False,
                            "tier": "manual_import",
                            "max_lookback_days": 365,
                        },
                        "health": {
                            "status": "healthy",
                            "last_success_at": None,
                            "consecutive_failures": 0,
                            "rate_limit_remaining": None,
                            "diagnostic_message": None,
                        },
                    }
                ],
            )

        if path == "/api/v1/ingestion/seed" and request.method == "POST":
            if self.fail_seed_500:
                return httpx.Response(
                    500,
                    json={"error_code": "internal_error", "message": "Seed failed."},
                )
            return httpx.Response(
                200,
                json={
                    "collection_job_id": str(uuid.uuid4()),
                    "items_raw": 1,
                    "items_norm": 10,
                    "items_skipped": 0,
                    "items_quarantined": 0,
                },
            )

        if path == "/api/v1/analytics/jobs" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            new_id = str(uuid.uuid4())
            now_iso = datetime(2026, 12, 11, 1, 5, tzinfo=UTC).isoformat()
            self.jobs.insert(
                0,
                {
                    "job_id": new_id,
                    "job_type": body["job_type"],
                    "status": "pending",
                    "attempts": 0,
                    "last_error": None,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                },
            )
            return httpx.Response(202, json={"enqueued": True, "background_job_id": new_id})

        if path == "/api/v1/analytics/jobs" and request.method == "GET":
            if self.fail_jobs_401:
                return httpx.Response(
                    401,
                    json={"error_code": "authentication_failed", "message": "Token expired."},
                )
            job_type = request.url.params.get("job_type")
            status = request.url.params.get("status")
            limit = int(request.url.params.get("limit", "20"))
            filtered = [
                j
                for j in self.jobs
                if (job_type is None or j["job_type"] == job_type)
                and (status is None or j["status"] == status)
            ]
            return httpx.Response(200, json=filtered[:limit])

        if path.startswith("/api/v1/analytics/jobs/"):
            jid = path.rsplit("/", 1)[-1]
            for j in self.jobs:
                if j["job_id"] == jid:
                    return httpx.Response(200, json=j)
            return httpx.Response(404, json={"detail": "Job not found."})

        return httpx.Response(404, json={"detail": "Not found"})


def test_api_client_happy_paths_and_error_handling() -> None:
    backend = _MockBackend(expected_token="secret-token")
    transport = httpx.MockTransport(backend)
    client = MIPApiClient("http://api:8000", bearer_token="secret-token", transport=transport)

    assert client.get_health().status == "ok"
    assert client.verify_auth().actor == "token-client"
    assert client.get_system_readiness().database == "ok"
    assert client.list_providers()[0].code == "sample_seed"
    assert client.seed_sample_dataset().items_norm == 10

    enqueued = client.enqueue_analytics_job(
        AnalyticsJobRequest(job_type="run_analytics", window_code="12m")
    )
    assert enqueued.enqueued is True and enqueued.background_job_id is not None
    assert client.get_analytics_job(enqueued.background_job_id).job_type == "run_analytics"
    assert len(client.list_analytics_jobs(job_type="run_analytics", limit=10)) == 2

    bad_client = MIPApiClient("http://api:8000", bearer_token="wrong", transport=transport)
    with pytest.raises(DashboardAuthError):
        bad_client.verify_auth()

    def _conn_error(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    err_client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(_conn_error))
    with pytest.raises(DashboardApiError, match="ConnectError"):
        err_client.get_health()

    def _non_json(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="bad gateway")

    bad_json_client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(_non_json))
    with pytest.raises(DashboardApiError, match="HTTP 502"):
        bad_json_client.get_health()


def _build_app_test(settings: DashboardSettings, transport: httpx.BaseTransport) -> AppTest:
    def _runner(*, settings, transport):  # type: ignore[no-untyped-def]
        from mip.dashboard.app import render_dashboard

        render_dashboard(settings=settings, transport=transport)

    return AppTest.from_function(_runner, kwargs={"settings": settings, "transport": transport})


def test_dashboard_localhost_none_seed_submit_and_monitor() -> None:
    backend = _MockBackend()
    settings = DashboardSettings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_API_BASE_URL="http://api:8000",
    )
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("System Readiness" in h.value for h in at.header)
    assert any("Bundled Sample Dataset" in str(df.value) for df in at.dataframe)

    # Seed sample dataset
    seed_btn = next(b for b in at.button if b.key == "btn_seed_sample")
    at = seed_btn.click().run()
    assert not at.exception
    assert any("Seed completed" in s.value for s in at.success)

    # Submit both analytics and clustering jobs
    both_btn = next(b for b in at.button if b.key == "btn_enqueue_both")
    at = both_btn.click().run()
    assert not at.exception
    assert any("Enqueued `run_analytics`" in i.value for i in at.info)

    # Filter job list to run_clustering
    type_flt = next(s for s in at.selectbox if s.key == "flt_job_type")
    at = type_flt.select("run_clustering").run()
    assert not at.exception
    assert (
        "GET",
        "/api/v1/analytics/jobs",
        {"limit": "20", "offset": "0", "job_type": "run_clustering"},
    ) in backend.requests

    # Enqueue single run_analytics job with market_code
    type_sel = next(s for s in at.selectbox if s.key == "sel_job_type")
    at = type_sel.select("run_analytics").run()
    at.text_input(key="txt_market_code").input("us")
    single_btn = next(b for b in at.button if b.key == "btn_enqueue_single")
    at = single_btn.click().run()
    assert any("Enqueued `run_analytics`" in i.value for i in at.info)

    # Filter to status with no matches renders info state
    status_flt = next(s for s in at.selectbox if s.key == "flt_job_status")
    at = status_flt.select("failed").run()
    assert any("No background jobs match" in i.value for i in at.info)

    # Empty providers & API 500 error rendering
    backend.empty_providers = True
    backend.fail_seed_500 = True
    seed_btn2 = next(b for b in at.button if b.key == "btn_seed_sample")
    at = seed_btn2.click().run()
    assert any("No providers are currently registered." in i.value for i in at.info)
    assert any("Seed failed." in e.value for e in at.error)


def test_dashboard_token_mode_ignores_env_token_and_enforces_login_logout() -> None:
    valid_token = "t" * 32
    backend = _MockBackend(expected_token=valid_token)
    settings = DashboardSettings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_BIND_HOST="192.0.2.10",
        MIP_PUBLIC_URL="http://192.0.2.10:8000",
        MIP_API_BASE_URL="http://api:8000",
        MIP_API_AUTH_TOKEN=valid_token,  # Must NOT auto-authenticate browser users
    )

    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert not any("System Readiness" in h.value for h in at.header)
    assert any(t.key == "login_token_input" for t in at.text_input)

    # Invalid token rejected
    at.text_input(key="login_token_input").input("wrong-token")
    at = at.button[0].click().run()
    assert any("Invalid Bearer token" in e.value for e in at.error)
    assert not any("System Readiness" in h.value for h in at.header)

    # Valid token unlocks dashboard
    at.text_input(key="login_token_input").input(valid_token)
    at = at.button[0].click().run()
    assert not at.exception
    assert any("System Readiness" in h.value for h in at.header)

    # Sign Out clears session and returns to login gate
    sign_out = next(b for b in at.button if b.key == "btn_sign_out")
    at = sign_out.click().run()
    assert not at.exception
    assert not any("System Readiness" in h.value for h in at.header)
    assert any(t.key == "login_token_input" for t in at.text_input)

    # Mid-session 401 clears token and returns to login gate
    at.text_input(key="login_token_input").input(valid_token)
    at = at.button[0].click().run()
    backend.fail_jobs_401 = True
    refresh_btn = next(b for b in at.button if b.key == "btn_refresh_jobs")
    at = refresh_btn.click().run()
    assert any(t.key == "login_token_input" for t in at.text_input)


def test_dashboard_reverse_proxy_mode_rejects_untrusted_and_accepts_verified_headers() -> None:
    service_token = "s" * 32
    proxy_secret = "p" * 32
    backend = _MockBackend(expected_token=service_token)
    settings = DashboardSettings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="https://192.0.2.10",
        MIP_API_BASE_URL="http://api:8000",
        MIP_API_AUTH_TOKEN=service_token,
        MIP_PROXY_SHARED_SECRET=proxy_secret,
    )

    class _FakeContext:
        def __init__(self, headers: dict[str, str]) -> None:
            self.headers = headers

    # Untrusted incoming Remote-User without proxy secret must be denied
    with patch("mip.dashboard.auth.st.context", _FakeContext({"Remote-User": "admin"})):
        at_bad = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert any("Authentication required" in e.value for e in at_bad.error)
    assert not any("System Readiness" in h.value for h in at_bad.header)

    # Verified proxy secret + identity unlocks using service token
    with patch(
        "mip.dashboard.auth.st.context",
        _FakeContext({"Remote-User": "elena", "X-MIP-Proxy-Secret": proxy_secret}),
    ):
        at_ok = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at_ok.exception
    assert any("System Readiness" in h.value for h in at_ok.header)
    assert any("Signed in as `elena`" in c.value for c in at_ok.caption)
