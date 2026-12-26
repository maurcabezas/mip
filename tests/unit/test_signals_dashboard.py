"""Unit tests for Phase 6.4.3b Early Signals Dashboard & API client."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from mip.api.schemas.signals import TransitionLifecycleRequest
from mip.dashboard.api_client import DashboardApiError, MIPApiClient

_NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def _sample_signal_payload(
    sig_id: uuid.UUID,
    *,
    state: str = "new",
    data_origin: str = "synthetic_only",
) -> dict[str, object]:
    return {
        "id": str(sig_id),
        "signal_fingerprint": "f" * 64,
        "topic_id": str(uuid.uuid4()),
        "signal_type": "emerging",
        "lifecycle_state": state,
        "provider_code": "sample_seed",
        "market_code": "US",
        "metric_name": "interest_index",
        "metric_scale": "relative_index",
        "granularity": "monthly",
        "detection_version": "v1.0",
        "config_hash": "c" * 64,
        "confidence": "MEDIUM",
        "contains_synthetic_data": data_origin in ("synthetic_only", "mixed"),
        "contains_real_data": data_origin in ("real_only", "mixed"),
        "data_origin": data_origin,
        "coverage_ratio": 1.0,
        "short_growth_pct": 22.5,
        "long_growth_pct": None,
        "robust_z_score": 1.8,
        "seasonal_strength": None,
        "evidence_observation_ids": ["obs-1", "obs-2"],
        "reasons": ["Sustained positive growth."],
        "config_json": {"window_code": "24m"},
        "created_by": "tester",
        "first_detected_at": _NOW.isoformat(),
        "updated_at": _NOW.isoformat(),
        "lifecycle_events": [
            {
                "id": str(uuid.uuid4()),
                "signal_id": str(sig_id),
                "previous_state": None,
                "new_state": "new",
                "actor": "tester",
                "reason": "Initial signal detection.",
                "created_at": _NOW.isoformat(),
            },
            {
                "id": str(uuid.uuid4()),
                "signal_id": str(sig_id),
                "previous_state": "new",
                "new_state": "strengthening",
                "actor": "system:signal_evolution",
                "reason": "prev_signal_id=abc; window_code=24m",
                "created_at": _NOW.isoformat(),
            },
        ],
    }


def test_api_client_signal_methods() -> None:
    sig_id = uuid.uuid4()
    payload = _sample_signal_payload(sig_id)
    updated_payload = _sample_signal_payload(sig_id, state="resolved")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/api/v1/signals":
            assert request.url.params.get("signal_type") == "emerging"
            assert request.url.params.get("limit") == "21"
            return httpx.Response(200, json=[payload])
        if request.method == "GET" and request.url.path == f"/api/v1/signals/{sig_id}":
            return httpx.Response(200, json=payload)
        if request.method == "PATCH" and request.url.path == f"/api/v1/signals/{sig_id}/lifecycle":
            return httpx.Response(200, json=updated_payload)
        return httpx.Response(404, json={"detail": "Not found"})

    client = MIPApiClient(
        base_url="http://api:8000",
        bearer_token="tok",
        transport=httpx.MockTransport(handler),
    )

    listed = client.list_signals(signal_type="emerging", limit=21, offset=0)
    assert len(listed) == 1
    assert listed[0].id == sig_id

    fetched = client.get_signal(sig_id)
    assert fetched.id == sig_id
    assert len(fetched.lifecycle_events) == 2

    moved = client.transition_signal_lifecycle(
        sig_id, TransitionLifecycleRequest(new_state="resolved", reason="Checked.")
    )
    assert moved.lifecycle_state == "resolved"

    with pytest.raises(DashboardApiError):
        client.get_signal(uuid.uuid4())


def test_apptest_early_signals_tab_pagination_and_manual_controls() -> None:
    sig_id = uuid.uuid4()
    payload = _sample_signal_payload(sig_id, state="new", data_origin="synthetic_only")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/v1/system/readiness":
            return httpx.Response(
                200,
                json={"status": "ready", "database": "ok", "pgvector": "ok", "migrations": "ok"},
            )
        if path == "/api/v1/signals":
            return httpx.Response(200, json=[payload] * 21)
        if path == f"/api/v1/signals/{sig_id}":
            return httpx.Response(200, json=payload)
        return httpx.Response(200, json=[])

    from mip.dashboard.config import DashboardSettings

    settings = DashboardSettings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_API_BASE_URL="http://api:8000",
    )

    def _run(cfg: object, tr: object) -> None:
        from mip.dashboard.app import render_dashboard

        render_dashboard(settings=cfg, transport=tr)  # type: ignore[arg-type]

    at = AppTest.from_function(
        _run, args=(settings, httpx.MockTransport(handler)), default_timeout=10
    ).run()
    assert not at.exception

    assert [t.label for t in at.tabs] == [
        "Niche Discovery",
        "Niche Comparisons",
        "Competitive Intelligence",
        "Early Signals",
        "Topic Explorer",
        "Reports",
        "AI Intelligence",
        "Operations",
    ]
    assert any("synthetic" in w.value.lower() for w in at.warning)

    # Missing metrics render as "n/a", never zero
    metrics = {m.label: m.value for m in at.metric}
    assert metrics.get("Long Growth") == "n/a"
    assert metrics.get("Seasonal Strength") == "n/a"

    # Manual target choices must never include strengthening or weakening
    target_box = at.selectbox(key=f"sig_target_state_{sig_id}")
    assert "strengthening" not in target_box.options
    assert "weakening" not in target_box.options
    assert at.button(key=f"sig_apply_transition_{sig_id}").disabled is True

    # Limit-plus-one pagination and filter reset
    at.button(key="signals_next_page").click().run()
    assert at.session_state["signals_offset"] == 20
    at.selectbox(key="signals_filter_type").set_value("emerging").run()
    assert at.session_state["signals_offset"] == 0
