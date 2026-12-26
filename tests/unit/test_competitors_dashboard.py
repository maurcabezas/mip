"""Unit tests for Phase 6.3.5 Competitive Intelligence dashboard & API client."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from mip.api.schemas.competitors import CreateLandscapeSnapshotRequest
from mip.competitors.landscape import LandscapeScope, build_landscape_snapshot
from mip.competitors.models import ListingObservation
from mip.dashboard.api_client import DashboardApiError, MIPApiClient

_NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)


def _sample_snapshot_payload(snap_id: uuid.UUID) -> dict[str, object]:
    obs = [
        ListingObservation(
            observation_id="o1",
            competitor_key="etsy:id:1",
            external_listing_id="L1",
            title="Botanical Tee",
            category="Apparel",
            asking_price=19.99,
            currency="USD",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="csv_import",
            source_ref="csv:imp-1:row:2",
            is_synthetic=True,
        )
    ]
    snap = build_landscape_snapshot(
        obs, scope=LandscapeScope(platform_code="etsy"), generated_at=_NOW
    )
    return {
        "id": str(snap_id),
        "snapshot_version": snap.snapshot_version,
        "platform_code": "etsy",
        "category": None,
        "confidence": snap.confidence.level,
        "data_origin": "synthetic_only",
        "contains_synthetic_data": True,
        "contains_real_data": False,
        "competitor_count": 1,
        "observation_count": 1,
        "result_checksum_sha256": "a" * 64,
        "scope": snap.scope.model_dump(mode="json"),
        "source_competitor_ids": ["c1"],
        "source_observation_ids": ["o1"],
        "source_import_ids": ["imp-1"],
        "result": snap.model_dump(mode="json"),
        "created_by": "tester",
        "created_at": _NOW.isoformat(),
    }


def _sample_competitor(comp_id: uuid.UUID) -> dict[str, object]:
    return {
        "id": str(comp_id),
        "identity_key": "etsy:id:1",
        "match_kind": "platform_external_id",
        "confirmed_identity": True,
        "canonical_name": "Acme Prints",
        "slug": "acme-prints",
        "platform_code": "etsy",
        "external_id": "1",
        "normalized_domain": None,
        "website_url": None,
        "metadata": {},
        "observation_count": 1,
        "created_at": _NOW.isoformat(),
        "updated_at": _NOW.isoformat(),
    }


def _sample_obs(comp_id: uuid.UUID) -> dict[str, object]:
    return {
        "id": str(uuid.uuid4()),
        "observation_key": "o1",
        "competitor_id": str(comp_id),
        "platform_code": "etsy",
        "external_listing_id": "L1",
        "title": "Botanical Tee",
        "listing_url": None,
        "category": "Apparel",
        "attributes": {},
        "asking_price": "19.9900",
        "currency": "USD",
        "price_type": "asking",
        "availability_status": "in_stock",
        "observed_at": _NOW.isoformat(),
        "collected_at": _NOW.isoformat(),
        "source_type": "csv_import",
        "source_ref": "csv:imp-1:row:2",
        "is_synthetic": True,
        "created_at": _NOW.isoformat(),
    }


def test_api_client_competitor_and_landscape_methods() -> None:
    comp_id, snap_id = uuid.uuid4(), uuid.uuid4()
    comp_payload = _sample_competitor(comp_id)
    obs_payload = _sample_obs(comp_id)
    snap_payload = _sample_snapshot_payload(snap_id)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/competitors":
            return httpx.Response(200, json=[comp_payload])
        if path == f"/api/v1/competitors/{comp_id}":
            return httpx.Response(200, json=comp_payload)
        if path == f"/api/v1/competitors/{comp_id}/observations":
            return httpx.Response(200, json=[obs_payload])
        if request.method == "POST" and path == "/api/v1/competitors/landscapes":
            return httpx.Response(201, json=snap_payload)
        if request.method == "GET" and path == "/api/v1/competitors/landscapes":
            return httpx.Response(200, json=[snap_payload])
        if path == f"/api/v1/competitors/landscapes/{snap_id}":
            return httpx.Response(200, json=snap_payload)
        if path == f"/api/v1/competitors/landscapes/{snap_id}/export":
            if request.url.params.get("format") == "markdown":
                return httpx.Response(200, text="# Snapshot\n")
            return httpx.Response(200, text='{"id": "x"}\n')
        return httpx.Response(404, json={"detail": "Not found"})

    client = MIPApiClient(
        base_url="http://api:8000",
        bearer_token="tok",
        transport=httpx.MockTransport(handler),
    )

    assert len(client.list_competitors(platform_code="etsy")) == 1
    assert client.get_competitor(comp_id).id == comp_id
    assert len(client.list_competitor_observations(comp_id)) == 1
    assert client.create_landscape_snapshot(CreateLandscapeSnapshotRequest()).id == snap_id
    assert len(client.list_landscape_snapshots(data_origin="synthetic_only")) == 1
    assert client.get_landscape_snapshot(snap_id).id == snap_id
    assert "# Snapshot" in client.export_landscape_snapshot(snap_id, export_format="markdown")
    assert '"id"' in client.export_landscape_snapshot(snap_id, export_format="json")

    with pytest.raises(DashboardApiError):
        client.get_landscape_snapshot(uuid.uuid4())


def test_apptest_competitive_intelligence_tab_and_pagination() -> None:
    comp_id, snap_id = uuid.uuid4(), uuid.uuid4()
    comp_payload = _sample_competitor(comp_id)
    obs_payload = _sample_obs(comp_id)
    snap_payload = _sample_snapshot_payload(snap_id)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/v1/system/readiness":
            return httpx.Response(
                200,
                json={"status": "ready", "database": "ok", "pgvector": "ok", "migrations": "ok"},
            )
        if path == "/api/v1/competitors":
            return httpx.Response(200, json=[comp_payload])
        if path == f"/api/v1/competitors/{comp_id}/observations":
            return httpx.Response(200, json=[obs_payload])
        if path == "/api/v1/competitors/landscapes":
            return httpx.Response(200, json=[snap_payload] * 21)
        if path == f"/api/v1/competitors/landscapes/{snap_id}/export":
            return httpx.Response(200, text="export-content")
        return httpx.Response(200, json=[])

    from mip.dashboard.config import DashboardSettings

    settings = DashboardSettings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_API_BASE_URL="http://api:8000",
    )
    transport = httpx.MockTransport(handler)

    def _run(cfg: object, tr: object) -> None:
        from mip.dashboard.app import render_dashboard

        render_dashboard(settings=cfg, transport=tr)  # type: ignore[arg-type]

    at = AppTest.from_function(_run, args=(settings, transport), default_timeout=10).run()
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

    next_btn = at.button(key="comp_snap_next")
    assert next_btn.disabled is False
    next_btn.click().run()
    assert at.session_state["comp_snapshot_offset"] == 20

    at.selectbox(key="comp_snap_filter_origin").set_value("synthetic_only").run()
    assert at.session_state["comp_snapshot_offset"] == 0


def test_apptest_obs_pagination_snapshot_creation_and_provenance() -> None:
    comp_id, snap_id = uuid.uuid4(), uuid.uuid4()
    comp_payload = _sample_competitor(comp_id)
    obs_payload = _sample_obs(comp_id)
    snap_payload = _sample_snapshot_payload(snap_id)
    snap_payload["data_origin"] = "mixed"
    snap_payload["contains_real_data"] = True

    def handler_mixed(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/v1/system/readiness":
            return httpx.Response(
                200,
                json={"status": "ready", "database": "ok", "pgvector": "ok", "migrations": "ok"},
            )
        if path == "/api/v1/competitors":
            return httpx.Response(200, json=[comp_payload])
        if path == f"/api/v1/competitors/{comp_id}/observations":
            return httpx.Response(200, json=[obs_payload] * 21)
        if request.method == "POST" and path == "/api/v1/competitors/landscapes":
            return httpx.Response(201, json=snap_payload)
        if path == "/api/v1/competitors/landscapes":
            return httpx.Response(200, json=[snap_payload])
        if path == f"/api/v1/competitors/landscapes/{snap_id}/export":
            return httpx.Response(200, text="ok")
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
        _run, args=(settings, httpx.MockTransport(handler_mixed)), default_timeout=10
    ).run()
    assert not at.exception
    assert any("mixed" in w.value.lower() for w in at.warning)

    # Observation next/prev pagination
    at.button(key="comp_obs_next").click().run()
    assert at.session_state["comp_obs_offset"] == 20
    at.button(key="comp_obs_prev").click().run()
    assert at.session_state["comp_obs_offset"] == 0

    # Successful snapshot creation
    at.button(key="comp_create_snapshot_btn").click().run()
    assert at.session_state["comp_snapshot_id"] == str(snap_id)
    assert any("saved" in s.value.lower() for s in at.success)

    # Real-only info banner
    real_snap = _sample_snapshot_payload(snap_id)
    real_snap["data_origin"] = "real_only"
    real_snap["contains_synthetic_data"] = False
    real_snap["contains_real_data"] = True

    def handler_real(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/competitors/landscapes":
            return httpx.Response(200, json=[real_snap])
        return handler_mixed(request)

    at_real = AppTest.from_function(
        _run, args=(settings, httpx.MockTransport(handler_real)), default_timeout=10
    ).run()
    assert not at_real.exception
    assert any("real_only" in info.value.lower() for info in at_real.info)
