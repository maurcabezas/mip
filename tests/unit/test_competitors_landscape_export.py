"""Unit tests for Phase 6.3.4.3 deterministic Landscape Snapshot exports."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from mip.api.dependencies import get_db_session
from mip.api.routes.competitors import router as competitors_router
from mip.api.security import AuthContext, require_auth
from mip.competitors.export import export_landscape_json, export_landscape_markdown
from mip.competitors.landscape import LandscapeScope, build_landscape_snapshot
from mip.competitors.models import ListingObservation
from mip.storage.models.competitors import CompetitiveLandscapeSnapshotRecord

_NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)


def _sample_record() -> tuple[uuid.UUID, CompetitiveLandscapeSnapshotRecord]:
    snap_id = uuid.uuid4()
    obs = [
        ListingObservation(
            observation_id="o1",
            competitor_key="etsy:id:1",
            external_listing_id="L1",
            title="Tee",
            category="Apparel",
            asking_price=19.99,
            currency="USD",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="csv_import",
            source_ref="csv:imp-1:row:2",
            is_synthetic=True,
        ),
        ListingObservation(
            observation_id="o2",
            competitor_key="etsy:id:2",
            external_listing_id="L2",
            title="Mug",
            category="Mugs",
            asking_price=12.50,
            currency="EUR",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="manual",
            source_ref="entry-1",
            is_synthetic=False,
        ),
    ]
    snap = build_landscape_snapshot(
        obs,
        scope=LandscapeScope(platform_code="etsy"),
        generated_at=_NOW,
    )
    rec = CompetitiveLandscapeSnapshotRecord(
        id=snap_id,
        snapshot_version=snap.snapshot_version,
        platform_code="etsy",
        category=None,
        confidence=snap.confidence.level,
        data_origin=snap.provenance.data_origin,
        contains_synthetic_data=True,
        contains_real_data=True,
        competitor_count=2,
        observation_count=2,
        result_checksum_sha256="b" * 64,
        scope_json=snap.scope.model_dump(mode="json"),
        source_competitor_ids_json=["c1", "c2"],
        source_observation_ids_json=["o1", "o2"],
        source_import_ids_json=["imp-1"],
        result_json=snap.model_dump(mode="json"),
        created_by="tester",
        created_at=_NOW,
    )
    return snap_id, rec


def test_export_json_and_markdown_deterministic() -> None:
    snap_id, rec = _sample_record()
    from mip.competitors.landscape import CompetitiveLandscapeSnapshot

    snap = CompetitiveLandscapeSnapshot.model_validate(rec.result_json)
    j1 = export_landscape_json(
        snapshot_id=snap_id,
        result_checksum_sha256=rec.result_checksum_sha256,
        snapshot=snap,
        source_competitor_ids=["c1", "c2"],
        source_observation_ids=["o1", "o2"],
        source_import_ids=["imp-1"],
        created_by="tester",
    )
    j2 = export_landscape_json(
        snapshot_id=snap_id,
        result_checksum_sha256=rec.result_checksum_sha256,
        snapshot=snap,
        source_competitor_ids=["c1", "c2"],
        source_observation_ids=["o1", "o2"],
        source_import_ids=["imp-1"],
        created_by="tester",
    )
    assert j1 == j2
    parsed = json.loads(j1)
    assert parsed["id"] == str(snap_id)
    assert parsed["snapshot"]["provenance"]["data_origin"] == "mixed"

    md = export_landscape_markdown(
        snapshot_id=snap_id,
        result_checksum_sha256=rec.result_checksum_sha256,
        snapshot=snap,
        source_competitor_ids=["c1", "c2"],
        source_observation_ids=["o1", "o2"],
        source_import_ids=["imp-1"],
        created_by="tester",
    )
    assert "Synthetic Data Warning" in md
    assert "Asking prices are not transaction prices" in md
    assert "| EUR | asking |" in md
    assert "| USD | asking |" in md
    assert "imp-1" in md


def test_export_api_endpoint_content_types_and_404() -> None:
    app = FastAPI()
    app.include_router(competitors_router)
    app.dependency_overrides[require_auth] = lambda: AuthContext(actor="tester", auth_mode="token")

    async def _fake_session() -> AsyncMock:  # type: ignore[misc]
        yield AsyncMock()

    app.dependency_overrides[get_db_session] = _fake_session
    client = TestClient(app)

    snap_id, rec = _sample_record()
    with patch(
        "mip.api.routes.competitors.get_landscape_snapshot",
        new=AsyncMock(return_value=rec),
    ):
        r_json = client.get(f"/api/v1/competitors/landscapes/{snap_id}/export?format=json")
        assert r_json.status_code == 200
        assert "application/json" in r_json.headers["content-type"]
        assert "attachment;" in r_json.headers["content-disposition"]

        r_md = client.get(f"/api/v1/competitors/landscapes/{snap_id}/export?format=markdown")
        assert r_md.status_code == 200
        assert "text/markdown" in r_md.headers["content-type"]
        assert ".md" in r_md.headers["content-disposition"]

        r_bad = client.get(f"/api/v1/competitors/landscapes/{snap_id}/export?format=xml")
        assert r_bad.status_code == 422

    with patch(
        "mip.api.routes.competitors.get_landscape_snapshot",
        new=AsyncMock(return_value=None),
    ):
        r_404 = client.get(f"/api/v1/competitors/landscapes/{uuid.uuid4()}/export?format=json")
        assert r_404.status_code == 404


def test_export_real_only_omits_synthetic_warning_and_unauth_returns_401() -> None:
    snap_id = uuid.uuid4()
    real_obs = [
        ListingObservation(
            observation_id="r1",
            competitor_key="etsy:id:1",
            external_listing_id="L1",
            title="Real Tee",
            category="Apparel",
            asking_price=19.99,
            currency="USD",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="manual",
            source_ref="entry-1",
            is_synthetic=False,
        )
    ]
    snap = build_landscape_snapshot(real_obs, scope=LandscapeScope(), generated_at=_NOW)
    md = export_landscape_markdown(
        snapshot_id=snap_id,
        result_checksum_sha256="c" * 64,
        snapshot=snap,
        source_competitor_ids=["c1"],
        source_observation_ids=["r1"],
        source_import_ids=[],
        created_by="tester",
    )
    assert "Synthetic Data Warning" not in md
    assert "`real_only`" in md

    from mip.api.app import create_app
    from mip.config.settings import Settings

    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="secret-token-for-test-only-1234567890",
    )
    app = create_app(settings)
    client = TestClient(app)
    r_unauth = client.get(f"/api/v1/competitors/landscapes/{snap_id}/export?format=json")
    assert r_unauth.status_code == 401
