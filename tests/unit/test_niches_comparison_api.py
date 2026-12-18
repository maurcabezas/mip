"""Unit tests for Phase 6.2.2 Niche Comparison service and API endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mip.api.dependencies import get_db_session
from mip.api.routes.niches import router as niches_router
from mip.api.security import require_auth
from mip.niches.comparison import COMPARISON_VERSION, compare_niches
from mip.niches.discovery import NicheScoringConfig
from mip.niches.service import (
    ComparisonInputError,
    ComparisonNotFoundError,
    ComparisonSourceIntegrityError,
    _record_to_candidate,
    create_and_persist_comparison,
)
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheComparisonRecord,
    NicheDiscoveryRunRecord,
)


def _make_run(
    *,
    status: str = "succeeded",
    window_code: str = "24m",
    config_json: dict[str, object] | None = None,
) -> NicheDiscoveryRunRecord:
    return NicheDiscoveryRunRecord(
        id=uuid.uuid4(),
        market_code="US",
        window_code=window_code,
        status=status,
        candidate_count=2,
        discovery_version="v1.0",
        scoring_version="v1.0",
        config_json=(
            config_json if config_json is not None else NicheScoringConfig().model_dump(mode="json")
        ),
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        completed_at=datetime(2026, 12, 1, tzinfo=UTC) if status == "succeeded" else None,
    )


def _make_cand(
    run_id: uuid.UUID,
    slug: str,
    *,
    score: float | None = 80.0,
    is_synth: bool = True,
) -> NicheCandidateRecord:
    rec = NicheCandidateRecord(
        id=uuid.uuid4(),
        run_id=run_id,
        slug=slug,
        title=slug,
        market_code="US",
        provider_code="sample_seed",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
        dominant_classification="Emerging",
        niche_score=score,
        confidence="HIGH",
        breadth_count=1,
        coverage_ratio=0.95,
        contains_synthetic_data=is_synth,
        contains_real_data=not is_synth,
        data_origin="synthetic_only" if is_synth else "real_only",
        missing_dimensions_json=["competition"],
        overlapping_niche_slugs_json=[],
        evidence_observation_ids_json=[],
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    rec.members = []
    return rec


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(niches_router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "test"}

    async def _fake_session() -> AsyncMock:  # type: ignore[misc]
        yield AsyncMock()

    app.dependency_overrides[get_db_session] = _fake_session
    return app


@pytest.mark.asyncio
async def test_service_validation_errors() -> None:
    session = AsyncMock()
    uid = uuid.uuid4()

    with pytest.raises(ComparisonInputError, match="At least two"):
        await create_and_persist_comparison(session, [uid])

    with pytest.raises(ComparisonInputError, match="Duplicate"):
        await create_and_persist_comparison(session, [uid, uid])


@pytest.mark.asyncio
async def test_service_missing_and_invalid_run_errors() -> None:
    session = AsyncMock()
    run_pending = _make_run(status="pending")
    c1 = _make_cand(run_pending.id, "n1")
    missing_id = uuid.uuid4()

    with patch(
        "mip.niches.service.get_niche_candidates_with_runs",
        new=AsyncMock(return_value=[(c1, run_pending)]),
    ):
        with pytest.raises(ComparisonNotFoundError) as exc_info:
            await create_and_persist_comparison(session, [c1.id, missing_id])
        assert exc_info.value.missing_ids == [missing_id]

    c2 = _make_cand(run_pending.id, "n2")
    with (
        patch(
            "mip.niches.service.get_niche_candidates_with_runs",
            new=AsyncMock(return_value=[(c1, run_pending), (c2, run_pending)]),
        ),
        pytest.raises(ComparisonSourceIntegrityError, match="not completed"),
    ):
        await create_and_persist_comparison(session, [c1.id, c2.id])


@pytest.mark.asyncio
async def test_service_invalid_scoring_config() -> None:
    session = AsyncMock()
    run_bad = _make_run(config_json={})
    c1 = _make_cand(run_bad.id, "n1")
    c2 = _make_cand(run_bad.id, "n2")

    with (
        patch(
            "mip.niches.service.get_niche_candidates_with_runs",
            new=AsyncMock(return_value=[(c1, run_bad), (c2, run_bad)]),
        ),
        pytest.raises(ComparisonSourceIntegrityError, match="missing stored scoring"),
    ):
        await create_and_persist_comparison(session, [c1.id, c2.id])


def test_api_comparison_routes_and_errors() -> None:
    app = _build_test_app()
    client = TestClient(app)

    # Fewer than two IDs -> 422
    resp = client.post("/api/v1/niches/comparisons", json={"niche_ids": [str(uuid.uuid4())]})
    assert resp.status_code == 422

    # Missing candidate -> 404
    id1, id2 = uuid.uuid4(), uuid.uuid4()
    with patch(
        "mip.api.routes.niches.create_and_persist_comparison",
        new=AsyncMock(side_effect=ComparisonNotFoundError([id2])),
    ):
        resp_404 = client.post(
            "/api/v1/niches/comparisons", json={"niche_ids": [str(id1), str(id2)]}
        )
    assert resp_404.status_code == 404
    assert str(id2) in resp_404.json()["detail"]

    # GET /comparisons must not collide with /{niche_id}
    with patch("mip.api.routes.niches.list_niche_comparisons", new=AsyncMock(return_value=[])):
        resp_list = client.get("/api/v1/niches/comparisons")
    assert resp_list.status_code == 200
    assert resp_list.json() == []

    # Create success -> 201
    run = _make_run()
    c1 = _make_cand(run.id, "alpha", score=82.0)
    c2 = _make_cand(run.id, "beta", score=70.0)
    from mip.niches.comparison import NicheComparisonInput

    dom_res = compare_niches(
        [
            NicheComparisonInput(niche_id=c1.id, run_id=run.id, candidate=_record_to_candidate(c1)),
            NicheComparisonInput(niche_id=c2.id, run_id=run.id, candidate=_record_to_candidate(c2)),
        ]
    )
    saved = NicheComparisonRecord(
        id=uuid.uuid4(),
        comparison_version=COMPARISON_VERSION,
        compatibility_status=dom_res.compatibility.status,
        confidence=dom_res.confidence,
        contains_synthetic_data=dom_res.contains_synthetic_data,
        contains_real_data=dom_res.contains_real_data,
        data_origin=dom_res.data_origin,
        winner_slug="alpha",
        candidate_niche_ids_json=[str(c1.id), str(c2.id)],
        compared_slugs_json=list(dom_res.compared_slugs),
        source_run_ids_json=[str(run.id)],
        scoring_versions_json={str(c1.id): "v1.0", str(c2.id): "v1.0"},
        result_json=dom_res.model_dump(mode="json"),
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    with patch(
        "mip.api.routes.niches.create_and_persist_comparison",
        new=AsyncMock(return_value=saved),
    ):
        resp_ok = client.post(
            "/api/v1/niches/comparisons",
            json={"niche_ids": [str(c1.id), str(c2.id)]},
        )
    assert resp_ok.status_code == 201
    assert resp_ok.json()["winner_slug"] == "alpha"
