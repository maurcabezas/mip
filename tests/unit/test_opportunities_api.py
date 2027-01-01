"""Unit tests for Phase 6.5.2 Opportunity Ranking API & exporters."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from mip.api.app import create_app
from mip.api.dependencies import get_db_session
from mip.api.security import AuthContext, require_auth
from mip.config.settings import Settings
from mip.opportunities.export import export_ranking_json, export_ranking_markdown
from mip.opportunities.models import (
    OPPORTUNITY_RANKING_VERSION,
    OpportunityInput,
    RankingWeightsConfig,
)
from mip.opportunities.scorer import compute_ranking_config_hash, rank_opportunities
from mip.opportunities.service import compute_result_checksum
from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord

_NOW = datetime(2027, 1, 1, 14, 0, tzinfo=UTC)


def _make_record(
    *,
    has_synth: bool = False,
    has_real: bool = True,
    empty: bool = False,
) -> OpportunityRankingSnapshotRecord:
    cfg = RankingWeightsConfig()
    items = (
        []
        if empty
        else [
            OpportunityInput(
                niche_id=str(uuid.uuid4()),
                niche_slug="alpha|pipe",
                title="Alpha",
                market_code="US",
                niche_score=80.0,
                coverage_ratio=0.9,
                contains_synthetic_data=has_synth,
                contains_real_data=has_real,
            )
        ]
    )
    res = rank_opportunities(items, generated_at=_NOW, config=cfg)
    res_json = res.model_dump(mode="json")
    return OpportunityRankingSnapshotRecord(
        id=uuid.uuid4(),
        ranking_version=OPPORTUNITY_RANKING_VERSION,
        config_hash=compute_ranking_config_hash(cfg),
        config_json=cfg.model_dump(mode="json"),
        generated_at=_NOW,
        contains_synthetic_data=res.contains_synthetic_data,
        contains_real_data=res.contains_real_data,
        data_origin=res.data_origin,
        opportunity_count=len(res.opportunities),
        result_json=res_json,
        result_checksum=compute_result_checksum(res_json),
        created_by="tester",
        created_at=_NOW,
    )


def _client(*, authed: bool = True) -> TestClient:
    app = create_app(
        Settings(MIP_AUTH_MODE="token", MIP_API_AUTH_TOKEN="test-token-only-for-unit-tests-0000")
    )
    if authed:
        app.dependency_overrides[require_auth] = lambda: AuthContext(
            actor="tester", auth_mode="token"
        )
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()
    return TestClient(app)


def test_unauthenticated_returns_401() -> None:
    client = _client(authed=False)
    sid = uuid.uuid4()
    assert client.post("/api/v1/opportunities/rankings", json={}).status_code == 401
    assert client.get("/api/v1/opportunities/rankings").status_code == 401
    assert client.get(f"/api/v1/opportunities/rankings/{sid}").status_code == 401
    assert client.get(f"/api/v1/opportunities/rankings/{sid}/export").status_code == 401


def test_create_list_get_and_404() -> None:
    rec = _make_record()
    client = _client()
    with (
        patch(
            "mip.api.routes.opportunities.generate_and_persist_ranking",
            new=AsyncMock(return_value=(rec, None)),
        ),
        patch(
            "mip.api.routes.opportunities.list_ranking_snapshots",
            new=AsyncMock(return_value=[rec]),
        ),
        patch(
            "mip.api.routes.opportunities.get_ranking_snapshot",
            new=AsyncMock(return_value=rec),
        ),
    ):
        resp = client.post("/api/v1/opportunities/rankings", json={})
        assert resp.status_code == 201
        assert resp.json()["id"] == str(rec.id)
        assert resp.json()["result_checksum"] == rec.result_checksum

        lst = client.get("/api/v1/opportunities/rankings?limit=10&offset=0&data_origin=real_only")
        assert lst.status_code == 200
        assert len(lst.json()) == 1

        det = client.get(f"/api/v1/opportunities/rankings/{rec.id}")
        assert det.status_code == 200
        assert det.json()["opportunity_count"] == 1

    with patch(
        "mip.api.routes.opportunities.get_ranking_snapshot",
        new=AsyncMock(return_value=None),
    ):
        assert client.get(f"/api/v1/opportunities/rankings/{uuid.uuid4()}").status_code == 404


def test_validation_and_export_json_markdown_and_banners() -> None:
    client = _client()
    bad = client.post(
        "/api/v1/opportunities/rankings",
        json={"config": {"niche_quality": 0.5, "signal_strength": 0.5}},
    )
    assert bad.status_code == 422

    synth_rec = _make_record(has_synth=True, has_real=False)
    unk_rec = _make_record(has_synth=False, has_real=False)
    empty_rec = _make_record(empty=True)

    with patch(
        "mip.api.routes.opportunities.get_ranking_snapshot",
        new=AsyncMock(return_value=synth_rec),
    ):
        exp_j = client.get(f"/api/v1/opportunities/rankings/{synth_rec.id}/export?format=json")
        assert exp_j.status_code == 200
        assert "application/json" in exp_j.headers["content-type"]
        assert exp_j.json()["result_checksum"] == synth_rec.result_checksum

        exp_m = client.get(f"/api/v1/opportunities/rankings/{synth_rec.id}/export?format=markdown")
        assert exp_m.status_code == 200
        assert "Synthetic Data Warning" in exp_m.text
        assert "alpha\\|pipe" in exp_m.text

        bad_fmt = client.get(f"/api/v1/opportunities/rankings/{synth_rec.id}/export?format=xml")
        assert bad_fmt.status_code == 422

    assert "Provenance Warning" in export_ranking_markdown(unk_rec)
    assert "No eligible opportunities" in export_ranking_markdown(empty_rec)
    assert export_ranking_json(synth_rec) == export_ranking_json(synth_rec)
