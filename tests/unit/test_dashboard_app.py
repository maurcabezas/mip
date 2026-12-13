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
        self.topics: list[dict[str, Any]] = []
        self.topic_details: dict[str, dict[str, Any]] = {}
        self.topic_timeseries: dict[str, dict[str, Any]] = {}
        self.clusters: list[dict[str, Any]] = []
        self.reports: dict[str, dict[str, Any]] = {}
        self.intelligence: dict[str, dict[str, Any]] = {}
        self.niche_runs: dict[str, dict[str, Any]] = {}
        self.niche_candidates: dict[str, dict[str, Any]] = {}
        self.ai_disabled: bool = False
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

        if path == "/api/v1/niches/discover" and request.method == "POST":
            rid = str(uuid.uuid4())
            jid = str(uuid.uuid4())
            now_iso = datetime(2026, 12, 13, 21, 45, tzinfo=UTC).isoformat()
            self.niche_runs[rid] = {
                "id": rid,
                "background_job_id": jid,
                "market_code": "US",
                "window_code": "24m",
                "status": "succeeded",
                "candidate_count": 1,
                "discovery_version": "v1.0",
                "scoring_version": "v1.0",
                "config_json": {},
                "error_message": None,
                "created_at": now_iso,
                "completed_at": now_iso,
            }
            nid = str(uuid.uuid4())
            self.niche_candidates[nid] = {
                "id": nid,
                "run_id": rid,
                "slug": "botanical-us-sample_seed",
                "title": "botanical",
                "source_cluster_id": None,
                "market_code": "US",
                "provider_code": "sample_seed",
                "metric_name": "interest_index",
                "metric_scale": "relative_index",
                "granularity": "monthly",
                "dominant_classification": "Emerging",
                "niche_score": 78.5,
                "confidence": "HIGH",
                "breadth_count": 2,
                "coverage_ratio": 0.95,
                "contains_synthetic_data": True,
                "contains_real_data": False,
                "data_origin": "synthetic_only",
                "missing_dimensions": ["competition"],
                "overlapping_niche_slugs": [],
                "evidence_observation_ids": [1, 2],
                "insufficient_data_reason": None,
                "members": [
                    {
                        "topic_id": str(uuid.uuid4()),
                        "topic_slug": "botanical-wall-art",
                        "topic_title": "botanical wall art",
                        "role": "core",
                        "weight": 0.9,
                    }
                ],
                "created_at": now_iso,
            }
            return httpx.Response(
                202, json={"run_id": rid, "background_job_id": jid, "status": "pending"}
            )

        if path == "/api/v1/niches/runs" and request.method == "GET":
            return httpx.Response(200, json=list(self.niche_runs.values()))

        if path.startswith("/api/v1/niches/runs/") and request.method == "GET":
            rid = path.split("/")[-1]
            if rid in self.niche_runs:
                return httpx.Response(200, json=self.niche_runs[rid])
            return httpx.Response(404, json={"detail": "Not found."})

        if path == "/api/v1/niches" and request.method == "GET":
            return httpx.Response(200, json=list(self.niche_candidates.values()))

        if path.startswith("/api/v1/niches/") and request.method == "GET":
            nid = path.split("/")[-1]
            if nid in self.niche_candidates:
                return httpx.Response(200, json=self.niche_candidates[nid])
            return httpx.Response(404, json={"detail": "Not found."})

        if path == "/api/v1/intelligence" and request.method == "GET":
            return httpx.Response(200, json=list(self.intelligence.values()))

        if path == "/api/v1/intelligence" and request.method == "POST":
            if self.ai_disabled:
                return httpx.Response(
                    503,
                    json={"detail": "AI intelligence is disabled (MIP_LLM_PROVIDER='none')."},
                )
            body = json.loads(request.content.decode("utf-8"))
            iid = str(uuid.uuid4())
            jid = str(uuid.uuid4())
            now_iso = datetime(2026, 12, 13, 15, 0, tzinfo=UTC).isoformat()
            self.intelligence[iid] = {
                "id": iid,
                "source_report_id": body["source_report_id"],
                "background_job_id": jid,
                "provider": "ollama",
                "model_name": "llama3.2",
                "prompt_version": body.get("prompt_version", "v1.0"),
                "status": "succeeded",
                "grounding_status": "passed",
                "grounding_passed": True,
                "grounding_issues": [],
                "verification_history": [],
                "intelligence": {
                    "executive_summary": "Grounded summary.",
                    "key_findings": ["Finding 1"],
                    "risks_and_uncertainties": [],
                    "next_research_steps": [],
                    "claims": [],
                },
                "token_usage": {"input_tokens": 10, "output_tokens": 5},
                "latency_ms": 12.0,
                "error_message": None,
                "approval_status": "pending",
                "approved_by": None,
                "approved_at": None,
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            return httpx.Response(
                202, json={"intelligence_id": iid, "background_job_id": jid, "status": "pending"}
            )

        if path.startswith("/api/v1/intelligence/") and path.endswith("/approve"):
            iid = path.split("/")[-2]
            rec = self.intelligence[iid]
            if not rec["grounding_passed"] or rec["approval_status"] != "pending":
                return httpx.Response(409, json={"detail": "Cannot approve."})
            rec["approval_status"] = "approved"
            rec["approved_by"] = "local-anonymous"
            rec["approved_at"] = datetime(2026, 12, 13, 15, 1, tzinfo=UTC).isoformat()
            return httpx.Response(200, json=rec)

        if path.startswith("/api/v1/intelligence/") and path.endswith("/reject"):
            iid = path.split("/")[-2]
            rec = self.intelligence[iid]
            rec["approval_status"] = "rejected"
            rec["approved_by"] = "local-anonymous"
            rec["approved_at"] = datetime(2026, 12, 13, 15, 1, tzinfo=UTC).isoformat()
            return httpx.Response(200, json=rec)

        if path.startswith("/api/v1/intelligence/") and request.method == "GET":
            iid = path.split("/")[-1]
            if iid in self.intelligence:
                return httpx.Response(200, json=self.intelligence[iid])
            return httpx.Response(404, json={"detail": "Not found."})

        if path == "/api/v1/reports" and request.method == "GET":
            summaries = [
                {k: v for k, v in r.items() if k != "report"} for r in self.reports.values()
            ]
            return httpx.Response(200, json=summaries)

        if path == "/api/v1/reports" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            rid = str(uuid.uuid4())
            now_iso = datetime(2026, 12, 11, 12, 0, tzinfo=UTC).isoformat()
            tid = body["topic_id"]
            report_obj = {
                "report_schema_version": "v1.0",
                "topic_id": tid,
                "topic_slug": "halloween-gothic-t-shirt",
                "topic_title": "halloween gothic t-shirt",
                "requested_window": body.get("window_code", "24m"),
                "generated_at": now_iso,
                "analytics_version": "v1.0",
                "scoring_formula_version": "v1.0",
                "config_version": "v1.0",
                "classification": "Seasonal",
                "classification_confidence": "HIGH",
                "opportunity_score": 72.5,
                "opportunity_confidence": "MEDIUM",
                "opportunity_band": "HIGH",
                "provenance": {
                    "provider_code": "sample_seed",
                    "market_code": "US",
                    "metric_name": "interest_index",
                    "metric_scale": "relative_index",
                    "granularity": "monthly",
                    "is_synthetic": True,
                    "is_relative_index": True,
                    "available_series_count": 1,
                    "selected_series_filters": {},
                    "evidence_observation_ids": [1, 2, 3],
                },
                "limitations": {
                    "requested_window": body.get("window_code", "24m"),
                    "point_count": 3,
                    "expected_points": 3,
                    "missing_points": 0,
                    "coverage_ratio": 1.0,
                    "missing_opportunity_dimensions": ["competition"],
                    "insufficient_data_reasons": [],
                    "warnings": ["Synthetic sample data: test"],
                },
                "sections": [
                    {
                        "key": "overview",
                        "title": "Topic Overview & Classification",
                        "summary": "Classified as Seasonal.",
                        "metrics": {"classification": "Seasonal"},
                        "insights": [],
                    }
                ],
            }
            full = {
                "report_id": rid,
                "topic_id": tid,
                "market_code": "US",
                "window_code": body.get("window_code", "24m"),
                "report_schema_version": "v1.0",
                "analytics_version": "v1.0",
                "scoring_formula_version": "v1.0",
                "config_version": "v1.0",
                "is_synthetic": True,
                "created_at": now_iso,
                "report": report_obj,
            }
            self.reports[rid] = full
            return httpx.Response(201, json=full)

        if path.startswith("/api/v1/reports/") and path.endswith("/export"):
            rid = path.split("/")[-2]
            if rid not in self.reports:
                return httpx.Response(404, json={"detail": "Report not found."})
            fmt = request.url.params.get("format", "markdown")
            if fmt == "json":
                return httpx.Response(200, json=self.reports[rid]["report"])
            return httpx.Response(
                200, text="# Market Intelligence Report: halloween gothic t-shirt"
            )

        if path.startswith("/api/v1/reports/") and request.method == "GET":
            rid = path.split("/")[-1]
            if rid in self.reports:
                return httpx.Response(200, json=self.reports[rid])
            return httpx.Response(404, json={"detail": "Report not found."})

        if path == "/api/v1/analytics/clusters" and request.method == "GET":
            return httpx.Response(200, json=self.clusters)

        if path == "/api/v1/analytics/topics" and request.method == "GET":
            return httpx.Response(200, json=self.topics)

        if path.startswith("/api/v1/analytics/topics/") and path.endswith("/timeseries"):
            tid = path.split("/")[-2]
            if tid in self.topic_timeseries:
                return httpx.Response(200, json=self.topic_timeseries[tid])
            return httpx.Response(404, json={"detail": "Topic not found."})

        if path.startswith("/api/v1/analytics/topics/") and request.method == "GET":
            tid = path.split("/")[-1]
            if tid in self.topic_details:
                return httpx.Response(200, json=self.topic_details[tid])
            return httpx.Response(404, json={"detail": "Topic not found."})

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


def _sample_timeseries_payload(tid: str) -> dict[str, Any]:
    now = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)
    return {
        "topic": {
            "id": tid,
            "slug": "halloween-gothic-t-shirt",
            "title": "halloween gothic t-shirt",
            "description": None,
            "status": "active",
            "created_at": now.isoformat(),
        },
        "requested_window": "24m",
        "available_series": [
            {
                "provider_code": "sample_seed",
                "market_code": "US",
                "metric_name": "interest_index",
                "metric_scale": "relative_index",
                "granularity": "monthly",
                "is_relative_index": True,
                "is_synthetic": True,
                "point_count": 3,
                "history_start": "2026-09-01T00:00:00+00:00",
                "history_end": "2026-11-01T00:00:00+00:00",
            }
        ],
        "selected_series": {
            "provider_code": "sample_seed",
            "market_code": "US",
            "metric_name": "interest_index",
            "metric_scale": "relative_index",
            "granularity": "monthly",
            "is_relative_index": True,
            "is_synthetic": True,
            "point_count": 3,
            "history_start": "2026-09-01T00:00:00+00:00",
            "history_end": "2026-11-01T00:00:00+00:00",
        },
        "moving_average_config": {
            "sma_short_window": 3,
            "sma_long_window": 12,
            "ema_span": 3,
            "ema_init": "first_observation",
        },
        "metrics": {
            "window_code": "24m",
            "granularity": "monthly",
            "metric_scale": "relative_index",
            "is_relative_index": True,
            "point_count": 3,
            "expected_points": 3,
            "missing_points": 0,
            "coverage_ratio": 1.0,
            "span_days": 61.0,
        },
        "points": [
            {
                "observation_id": 1,
                "observed_at": "2026-09-01T00:00:00+00:00",
                "value": 30.0,
                "sma_short": None,
                "sma_long": None,
                "ema": 30.0,
                "is_outlier": False,
            },
            {
                "observation_id": 2,
                "observed_at": "2026-10-01T00:00:00+00:00",
                "value": 95.0,
                "sma_short": None,
                "sma_long": None,
                "ema": 62.5,
                "is_outlier": True,
            },
            {
                "observation_id": 3,
                "observed_at": "2026-11-01T00:00:00+00:00",
                "value": 35.0,
                "sma_short": 53.3333,
                "sma_long": None,
                "ema": 48.75,
                "is_outlier": False,
            },
        ],
        "warnings": [
            "Synthetic sample data: observations are generated for demonstration and testing.",
            "Values represent a relative index (0-100), not absolute search or sales volume.",
        ],
    }


def test_api_client_topics_and_timeseries() -> None:
    tid = str(uuid.uuid4())
    backend = _MockBackend()
    ts_payload = _sample_timeseries_payload(tid)
    backend.topics = [ts_payload["topic"]]
    backend.topic_details[tid] = {
        "topic": ts_payload["topic"],
        "trends": [],
        "opportunities": [],
    }
    backend.topic_timeseries[tid] = ts_payload

    client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(backend))
    topics = client.list_topics()
    assert len(topics) == 1 and str(topics[0].id) == tid
    detail = client.get_topic_detail(uuid.UUID(tid))
    assert str(detail.topic.id) == tid
    ts = client.get_topic_timeseries(
        uuid.UUID(tid),
        window_code="24m",
        provider_code="sample_seed",
        market_code="US",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
    )
    assert ts.selected_series is not None and ts.selected_series.is_synthetic is True
    assert len(ts.points) == 3


def test_build_timeseries_figure_traces_and_empty_state() -> None:
    from mip.api.schemas.analytics import TopicTimeSeriesResponse
    from mip.dashboard.charts import build_timeseries_figure

    tid = str(uuid.uuid4())
    ts = TopicTimeSeriesResponse.model_validate(_sample_timeseries_payload(tid))
    fig = build_timeseries_figure(ts)
    trace_names = [t.name for t in fig.data]
    assert "Observed" in trace_names
    assert "SMA (3)" in trace_names
    assert "EMA (3)" in trace_names
    assert "Outlier" in trace_names
    assert "0–100 relative index" in fig.layout.yaxis.title.text

    empty_ts = ts.model_copy(update={"points": []})
    empty_fig = build_timeseries_figure(empty_ts)
    assert len(empty_fig.data) == 0


def test_apptest_topic_explorer_renders_topic_and_chart() -> None:
    tid = str(uuid.uuid4())
    backend = _MockBackend()
    ts_payload = _sample_timeseries_payload(tid)
    backend.topics = [ts_payload["topic"]]
    backend.topic_details[tid] = {
        "topic": ts_payload["topic"],
        "trends": [
            {
                "id": str(uuid.uuid4()),
                "topic_id": tid,
                "market_id": str(uuid.uuid4()),
                "window_code": "24m",
                "classification": "Seasonal",
                "confidence": "HIGH",
                "analytics_version": "v1.0",
                "config_version": "v1.0",
                "metrics_json": {"seasonality": {"is_seasonal": True, "peak_months": [10]}},
                "computed_at": datetime(2026, 12, 11, 1, 0, tzinfo=UTC).isoformat(),
            }
        ],
        "opportunities": [],
    }
    backend.topic_timeseries[tid] = ts_payload

    settings = DashboardSettings(_env_file=None, MIP_AUTH_MODE="none")
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("Topic Explorer" in h.value for h in at.header)
    assert any("Synthetic sample data" in i.value for i in at.info)
    assert any("relative index (0-100)" in w.value for w in at.warning)


def test_api_client_list_clusters() -> None:
    backend = _MockBackend()
    cid = str(uuid.uuid4())
    rid = str(uuid.uuid4())
    tid = str(uuid.uuid4())
    backend.clusters = [
        {
            "id": cid,
            "run_id": rid,
            "label": "botanical",
            "algorithm": "agglomerative_lexical",
            "algorithm_version": "v1.0",
            "config_json": {"embedding_provider": "none", "model_name": "none"},
            "coherence_score": 0.82,
            "member_count": 1,
            "members": [
                {
                    "subject_type": "topic",
                    "subject_id": tid,
                    "distance_to_centroid": 0.1,
                    "membership_prob": 0.9,
                }
            ],
            "created_at": datetime(2026, 12, 11, 1, 0, tzinfo=UTC).isoformat(),
        }
    ]
    client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(backend))
    clusters = client.list_clusters()
    assert len(clusters) == 1
    assert clusters[0].algorithm == "agglomerative_lexical"
    assert clusters[0].members[0].subject_type == "topic"


def test_validate_series_compatibility_and_comparison_figure() -> None:
    from mip.api.schemas.analytics import TopicTimeSeriesResponse
    from mip.dashboard.charts import build_comparison_figure, validate_series_compatibility

    tid1 = str(uuid.uuid4())
    tid2 = str(uuid.uuid4())
    primary = TopicTimeSeriesResponse.model_validate(_sample_timeseries_payload(tid1))
    compat_payload = _sample_timeseries_payload(tid2)
    compat_payload["topic"]["title"] = "botanical wall art"
    compatible = TopicTimeSeriesResponse.model_validate(compat_payload)

    res_ok = validate_series_compatibility(primary, compatible)
    assert res_ok.compatible is True
    assert res_ok.overlap_start is not None and res_ok.overlap_end is not None

    fig = build_comparison_figure(primary, [compatible])
    assert [t.name for t in fig.data] == ["halloween gothic t-shirt", "botanical wall art"]

    incompat_payload = _sample_timeseries_payload(tid2)
    incompat_payload["selected_series"]["metric_scale"] = "absolute_count"
    incompatible = TopicTimeSeriesResponse.model_validate(incompat_payload)
    res_bad = validate_series_compatibility(primary, incompatible)
    assert res_bad.compatible is False
    assert res_bad.reason is not None and "Incompatible series" in res_bad.reason

    non_overlap_payload = _sample_timeseries_payload(tid2)
    for pt in non_overlap_payload["points"]:
        pt["observed_at"] = pt["observed_at"].replace("2026-", "2024-")
    non_overlap = TopicTimeSeriesResponse.model_validate(non_overlap_payload)
    res_no_overlap = validate_series_compatibility(primary, non_overlap)
    assert res_no_overlap.compatible is False
    assert (
        res_no_overlap.reason is not None and "no overlapping date range" in res_no_overlap.reason
    )


def test_apptest_clusters_and_provenance_sections() -> None:
    tid1 = str(uuid.uuid4())
    tid2 = str(uuid.uuid4())
    backend = _MockBackend()
    ts1 = _sample_timeseries_payload(tid1)
    ts2 = _sample_timeseries_payload(tid2)
    ts2["topic"]["title"] = "botanical wall art"
    backend.topics = [ts1["topic"], ts2["topic"]]
    backend.topic_details = {
        tid1: {"topic": ts1["topic"], "trends": [], "opportunities": []},
        tid2: {"topic": ts2["topic"], "trends": [], "opportunities": []},
    }
    backend.topic_timeseries = {tid1: ts1, tid2: ts2}
    backend.clusters = [
        {
            "id": str(uuid.uuid4()),
            "run_id": str(uuid.uuid4()),
            "label": "seasonal-cluster",
            "algorithm": "agglomerative_lexical",
            "algorithm_version": "v1.0",
            "config_json": {"embedding_provider": "none", "model_name": "none"},
            "coherence_score": 0.75,
            "member_count": 2,
            "members": [
                {
                    "subject_type": "topic",
                    "subject_id": tid1,
                    "distance_to_centroid": 0.1,
                    "membership_prob": 0.9,
                },
                {
                    "subject_type": "topic",
                    "subject_id": tid2,
                    "distance_to_centroid": 0.2,
                    "membership_prob": 0.85,
                },
            ],
            "created_at": datetime(2026, 12, 11, 1, 0, tzinfo=UTC).isoformat(),
        }
    ]

    settings = DashboardSettings(_env_file=None, MIP_AUTH_MODE="none")
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("Lexical (token+trigram)" in m.value for m in at.markdown)
    assert any("Synthetic sample dataset" in m.value for m in at.markdown)


def test_api_client_reports_and_apptest_reports_tab() -> None:
    from mip.api.schemas.reports import GenerateReportRequest

    tid = str(uuid.uuid4())
    backend = _MockBackend()
    ts_payload = _sample_timeseries_payload(tid)
    backend.topics = [ts_payload["topic"]]
    backend.topic_details[tid] = {"topic": ts_payload["topic"], "trends": [], "opportunities": []}
    backend.topic_timeseries[tid] = ts_payload

    client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(backend))
    created = client.generate_report(
        GenerateReportRequest(topic_id=uuid.UUID(tid), window_code="24m")
    )
    assert created.is_synthetic is True
    assert len(client.list_reports()) == 1
    fetched = client.get_report(created.report_id)
    assert fetched.report_id == created.report_id
    md_text = client.export_report(created.report_id, export_format="markdown")
    assert "# Market Intelligence Report:" in md_text
    json_text = client.export_report(created.report_id, export_format="json")
    assert "halloween-gothic-t-shirt" in json_text

    settings = DashboardSettings(_env_file=None, MIP_AUTH_MODE="none")
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("Market Intelligence Reports" in h.value for h in at.header)
    assert any("Classified as Seasonal." in m.value for m in at.markdown)


def test_api_client_intelligence_and_apptest_tab() -> None:
    from mip.api.schemas.intelligence import GenerateIntelligenceRequest
    from mip.api.schemas.reports import GenerateReportRequest

    tid = str(uuid.uuid4())
    backend = _MockBackend()
    ts_payload = _sample_timeseries_payload(tid)
    backend.topics = [ts_payload["topic"]]
    backend.topic_details[tid] = {"topic": ts_payload["topic"], "trends": [], "opportunities": []}
    backend.topic_timeseries[tid] = ts_payload

    client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(backend))
    rep = client.generate_report(GenerateReportRequest(topic_id=uuid.UUID(tid), window_code="24m"))

    backend.ai_disabled = True
    with pytest.raises(DashboardApiError) as exc_503:
        client.request_intelligence(GenerateIntelligenceRequest(source_report_id=rep.report_id))
    assert exc_503.value.status_code == 503

    backend.ai_disabled = False
    enq = client.request_intelligence(GenerateIntelligenceRequest(source_report_id=rep.report_id))
    assert enq.status == "pending"
    assert len(client.list_intelligence()) == 1
    det = client.get_intelligence(enq.intelligence_id)
    assert det.grounding_passed is True
    app_rec = client.approve_intelligence(enq.intelligence_id)
    assert app_rec.approval_status == "approved"

    settings = DashboardSettings(_env_file=None, MIP_AUTH_MODE="none")
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("AI Intelligence" in h.value for h in at.header)
    assert any("Grounded summary." in m.value for m in at.markdown)


def test_api_client_niches_and_apptest_tab() -> None:
    from mip.api.schemas.niches import DiscoverNichesRequest

    backend = _MockBackend()
    client = MIPApiClient("http://api:8000", transport=httpx.MockTransport(backend))
    enq = client.discover_niches(DiscoverNichesRequest(market_code="US", window_code="24m"))
    assert enq.status == "pending"
    assert len(client.list_niche_runs()) == 1
    assert client.get_niche_run(enq.run_id).status == "succeeded"
    cands = client.list_niches(run_id=enq.run_id)
    assert len(cands) == 1 and cands[0].data_origin == "synthetic_only"
    assert client.get_niche_detail(cands[0].id).title == "botanical"

    settings = DashboardSettings(_env_file=None, MIP_AUTH_MODE="none")
    at = _build_app_test(settings, httpx.MockTransport(backend)).run()
    assert not at.exception
    assert any("Niche Discovery" in h.value for h in at.header)
    assert any("Niche: botanical" in s.value for s in at.subheader)
