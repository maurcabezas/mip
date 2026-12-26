"""Unit tests for Phase 6.2.3 Niche Comparison API client methods."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest

from mip.dashboard.api_client import DashboardApiError, MIPApiClient
from mip.niches.comparison import (
    COMPARISON_VERSION,
    CompatibilityAssessment,
    NicheComparisonResult,
    NicheDimensionDelta,
)


def _sample_comparison_payload(
    comp_id: uuid.UUID, id1: uuid.UUID, id2: uuid.UUID
) -> dict[str, object]:
    run_id = uuid.uuid4()
    result = NicheComparisonResult(
        comparison_version=COMPARISON_VERSION,
        compared_slugs=["alpha", "beta"],
        compatibility=CompatibilityAssessment(status="comparable"),
        dimensions=[
            NicheDimensionDelta(
                dimension="niche_score",
                values_by_slug={"alpha": 82.0, "beta": 70.0},
                winner_slug="alpha",
                comparable=True,
            )
        ],
        similarities=[],
        contains_synthetic_data=True,
        contains_real_data=False,
        data_origin="synthetic_only",
        missing_dimensions=["competition"],
        confidence="HIGH",
    )
    return {
        "id": str(comp_id),
        "comparison_version": COMPARISON_VERSION,
        "compatibility_status": "comparable",
        "confidence": "HIGH",
        "contains_synthetic_data": True,
        "contains_real_data": False,
        "data_origin": "synthetic_only",
        "winner_slug": "alpha",
        "candidate_niche_ids": [str(id1), str(id2)],
        "compared_slugs": ["alpha", "beta"],
        "source_run_ids": [str(run_id)],
        "scoring_versions": {str(id1): "v1.0", str(id2): "v1.0"},
        "result": result.model_dump(mode="json"),
        "created_at": datetime(2026, 12, 18, 22, 0, tzinfo=UTC).isoformat(),
    }


def test_api_client_niche_comparison_methods() -> None:
    comp_id, id1, id2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    payload = _sample_comparison_payload(comp_id, id1, id2)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/niches/comparisons":
            return httpx.Response(201, json=payload)
        if request.method == "GET" and request.url.path == "/api/v1/niches/comparisons":
            assert request.url.params.get("compatibility_status") == "comparable"
            assert request.url.params.get("data_origin") == "synthetic_only"
            assert request.url.params.get("limit") == "21"
            return httpx.Response(200, json=[payload])
        if request.method == "GET" and request.url.path == f"/api/v1/niches/comparisons/{comp_id}":
            return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"detail": "Not found"})

    client = MIPApiClient(
        base_url="http://api:8000",
        bearer_token="test-token",
        transport=httpx.MockTransport(handler),
    )

    created = client.create_niche_comparison([id1, id2])
    assert created.id == comp_id
    assert created.winner_slug == "alpha"

    listed = client.list_niche_comparisons(
        compatibility_status="comparable",
        data_origin="synthetic_only",
        limit=21,
        offset=0,
    )
    assert len(listed) == 1
    assert listed[0].id == comp_id

    fetched = client.get_niche_comparison(comp_id)
    assert fetched.id == comp_id

    with pytest.raises(DashboardApiError):
        client.get_niche_comparison(uuid.uuid4())


def _sample_candidate(
    niche_id: uuid.UUID, run_id: uuid.UUID, slug: str, origin: str
) -> dict[str, object]:
    is_synth = origin in ("synthetic_only", "mixed")
    is_real = origin in ("real_only", "mixed")
    return {
        "id": str(niche_id),
        "run_id": str(run_id),
        "slug": slug,
        "title": slug.title(),
        "source_cluster_id": None,
        "market_code": "US",
        "provider_code": "sample_seed",
        "metric_name": "interest_index",
        "metric_scale": "relative_index",
        "granularity": "monthly",
        "dominant_classification": "Emerging",
        "niche_score": 80.0,
        "confidence": "HIGH",
        "breadth_count": 1,
        "coverage_ratio": 0.95,
        "contains_synthetic_data": is_synth,
        "contains_real_data": is_real,
        "data_origin": origin,
        "missing_dimensions": ["competition"],
        "overlapping_niche_slugs": [],
        "evidence_observation_ids": [],
        "insufficient_data_reason": None,
        "members": [],
        "created_at": datetime(2026, 12, 18, 22, 0, tzinfo=UTC).isoformat(),
    }


def _build_comparison_apptest(handler: object) -> object:
    from streamlit.testing.v1 import AppTest

    from mip.dashboard.config import DashboardSettings

    settings = DashboardSettings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_API_BASE_URL="http://api:8000",
    )
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]

    def _run(cfg: object, tr: object) -> None:
        from mip.dashboard.app import render_dashboard

        render_dashboard(settings=cfg, transport=tr)  # type: ignore[arg-type]

    return AppTest.from_function(_run, args=(settings, transport), default_timeout=10)


def test_apptest_comparison_creation_warnings_and_pagination() -> None:
    id1, id2, run1, run2, comp_id = (
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
    )
    c1 = _sample_candidate(id1, run1, "alpha", "synthetic_only")
    c2 = _sample_candidate(id2, run2, "beta", "real_only")

    incompat_result = NicheComparisonResult(
        comparison_version=COMPARISON_VERSION,
        compared_slugs=["alpha", "beta"],
        compatibility=CompatibilityAssessment(
            status="not_comparable",
            reasons=["Incompatible metric scales."],
            excluded_dimensions=["niche_score"],
            scoring_compatible=False,
            temporal_compatible=False,
        ),
        dimensions=[
            NicheDimensionDelta(
                dimension="niche_score",
                values_by_slug={"alpha": 80.0, "beta": 80.0},
                winner_slug=None,
                comparable=False,
                note="Contextual only; not directly comparable.",
            )
        ],
        similarities=[],
        contains_synthetic_data=True,
        contains_real_data=True,
        data_origin="mixed",
        missing_dimensions=["competition"],
        confidence="INSUFFICIENT",
    )
    comp_payload: dict[str, object] = {
        "id": str(comp_id),
        "comparison_version": COMPARISON_VERSION,
        "compatibility_status": "not_comparable",
        "confidence": "INSUFFICIENT",
        "contains_synthetic_data": True,
        "contains_real_data": True,
        "data_origin": "mixed",
        "winner_slug": None,
        "candidate_niche_ids": [str(id1), str(id2)],
        "compared_slugs": ["alpha", "beta"],
        "source_run_ids": [str(run1), str(run2)],
        "scoring_versions": {str(id1): "v1.0", str(id2): "v1.0"},
        "result": incompat_result.model_dump(mode="json"),
        "created_at": datetime(2026, 12, 18, 22, 0, tzinfo=UTC).isoformat(),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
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
            return httpx.Response(200, json=[])
        if path == "/api/v1/jobs":
            return httpx.Response(200, json=[])
        if path == "/api/v1/analytics/topics":
            return httpx.Response(200, json=[])
        if path == "/api/v1/reports":
            return httpx.Response(200, json=[])
        if path == "/api/v1/intelligence":
            return httpx.Response(200, json=[])
        if path == "/api/v1/niches/runs":
            return httpx.Response(200, json=[])
        if path == "/api/v1/niches":
            return httpx.Response(200, json=[c1, c2])
        if request.method == "POST" and path == "/api/v1/niches/comparisons":
            return httpx.Response(201, json=comp_payload)
        if request.method == "GET" and path == "/api/v1/niches/comparisons":
            return httpx.Response(200, json=[comp_payload] * 21)
        if path == f"/api/v1/niches/comparisons/{comp_id}":
            return httpx.Response(200, json=comp_payload)
        return httpx.Response(200, json=[])

    at = _build_comparison_apptest(handler).run()  # type: ignore[attr-defined]
    assert not at.exception

    # All 8 tabs rendered
    tab_labels = [t.label for t in at.tabs]
    assert tab_labels == [
        "Niche Discovery",
        "Niche Comparisons",
        "Competitive Intelligence",
        "Early Signals",
        "Topic Explorer",
        "Reports",
        "AI Intelligence",
        "Operations",
    ]

    # Fewer than 2 selected -> Compare Niches button disabled
    compare_btn = at.button(key="compare_niches_btn")
    assert compare_btn.disabled is True

    # Mixed provenance warning rendered & null winner shown
    warnings = [w.value for w in at.warning]
    assert any("mixed" in w.lower() and "synthetic" in w.lower() for w in warnings)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics.get("Compatibility") == "not_comparable"
    assert metrics.get("Winner") == "None"

    # Next page button enabled because limit+1 (21) records returned
    next_btn = at.button(key="comp_next_page")
    assert next_btn.disabled is False
    next_btn.click().run()
    assert at.session_state["comparison_history_offset"] == 20

    # Changing filter resets pagination offset to 0
    at.selectbox(key="comparison_filter_origin").set_value("mixed").run()
    assert at.session_state["comparison_history_offset"] == 0
