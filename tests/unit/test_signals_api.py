"""Unit tests for Phase 6.4.2 Early Signal Persistence & API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mip.api.dependencies import get_db_session
from mip.api.routes.signals import router as signals_router
from mip.api.security import AuthContext, require_auth
from mip.signals.models import SeriesIdentity, SignalDetectionConfig
from mip.signals.service import (
    SignalLifecycleConflictError,
    compute_config_hash,
    compute_signal_fingerprint,
    transition_signal_lifecycle,
)
from mip.storage.models.signals import DetectedSignalRecord

_NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
_IDENTITY = SeriesIdentity(
    provider_code="sample_seed",
    market_code="US",
    metric_name="interest_index",
    metric_scale="relative_index",
    granularity="monthly",
)


def _signal_rec(*, state: str = "new") -> DetectedSignalRecord:
    return DetectedSignalRecord(
        id=uuid.uuid4(),
        signal_fingerprint="f" * 64,
        topic_id=uuid.uuid4(),
        signal_type="emerging",
        lifecycle_state=state,
        provider_code="sample_seed",
        market_code="US",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
        detection_version="v1.0",
        config_hash="c" * 64,
        confidence="MEDIUM",
        contains_synthetic_data=True,
        contains_real_data=False,
        data_origin="synthetic_only",
        coverage_ratio=1.0,
        short_growth_pct=20.0,
        long_growth_pct=10.0,
        robust_z_score=1.5,
        seasonal_strength=None,
        evidence_observation_ids_json=["o1", "o2"],
        reasons_json=["Sustained positive growth."],
        config_json=SignalDetectionConfig().model_dump(mode="json"),
        created_by="tester",
        first_detected_at=_NOW,
        updated_at=_NOW,
    )


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(signals_router)
    app.dependency_overrides[require_auth] = lambda: AuthContext(actor="tester", auth_mode="token")

    async def _fake_session() -> AsyncMock:  # type: ignore[misc]
        yield AsyncMock()

    app.dependency_overrides[get_db_session] = _fake_session
    return app


def test_fingerprint_is_config_aware_and_order_independent() -> None:
    cfg1 = SignalDetectionConfig(emerging_short_growth_pct=15.0)
    cfg2 = SignalDetectionConfig(emerging_short_growth_pct=20.0)
    h1 = compute_config_hash(cfg1)
    h2 = compute_config_hash(cfg2)
    assert h1 != h2

    fp1 = compute_signal_fingerprint(
        series_identity=_IDENTITY,
        signal_type="emerging",
        detection_version="v1.0",
        config_hash=h1,
        evidence_observation_ids=["o2", "o1"],
    )
    fp2 = compute_signal_fingerprint(
        series_identity=_IDENTITY,
        signal_type="emerging",
        detection_version="v1.0",
        config_hash=h1,
        evidence_observation_ids=["o1", "o2"],
    )
    fp3 = compute_signal_fingerprint(
        series_identity=_IDENTITY,
        signal_type="emerging",
        detection_version="v1.0",
        config_hash=h2,
        evidence_observation_ids=["o1", "o2"],
    )
    assert fp1 == fp2
    assert fp1 != fp3


@pytest.mark.asyncio
async def test_manual_lifecycle_disallows_strengthening_and_terminal_transitions() -> None:
    session = AsyncMock()
    rec_new = _signal_rec(state="new")
    with (
        patch("mip.signals.service.get_signal_for_update", new=AsyncMock(return_value=rec_new)),
        pytest.raises(SignalLifecycleConflictError, match="not allowed"),
    ):
        await transition_signal_lifecycle(
            session, signal_id=rec_new.id, new_state="strengthening", actor="tester"
        )

    rec_resolved = _signal_rec(state="resolved")
    with (
        patch(
            "mip.signals.service.get_signal_for_update",
            new=AsyncMock(return_value=rec_resolved),
        ),
        pytest.raises(SignalLifecycleConflictError, match="Invalid lifecycle transition"),
    ):
        await transition_signal_lifecycle(
            session, signal_id=rec_resolved.id, new_state="active", actor="tester"
        )


def test_signals_api_routes() -> None:
    app = _build_app()
    client = TestClient(app)
    rec = _signal_rec()

    with patch("mip.api.routes.signals.list_signals", new=AsyncMock(return_value=[rec])):
        r_list = client.get("/api/v1/signals")
    assert r_list.status_code == 200
    assert len(r_list.json()) == 1

    with (
        patch("mip.api.routes.signals.get_signal", new=AsyncMock(return_value=rec)),
        patch(
            "mip.api.routes.signals.list_signal_lifecycle_events",
            new=AsyncMock(return_value=[]),
        ),
    ):
        r_get = client.get(f"/api/v1/signals/{rec.id}")
    assert r_get.status_code == 200
    assert r_get.json()["signal_type"] == "emerging"

    with patch("mip.api.routes.signals.get_signal", new=AsyncMock(return_value=None)):
        r_404 = client.get(f"/api/v1/signals/{uuid.uuid4()}")
    assert r_404.status_code == 404

    with patch(
        "mip.api.routes.signals.transition_signal_lifecycle",
        new=AsyncMock(side_effect=SignalLifecycleConflictError("blocked")),
    ):
        r_409 = client.patch(
            f"/api/v1/signals/{rec.id}/lifecycle",
            json={"new_state": "strengthening"},
        )
    assert r_409.status_code == 409


def test_signals_unauthenticated_returns_401() -> None:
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

    assert client.get("/api/v1/signals").status_code == 401
    assert client.get(f"/api/v1/signals/{uuid.uuid4()}").status_code == 401
    assert (
        client.post(
            "/api/v1/signals/detect",
            json={"topic_id": str(uuid.uuid4()), "window_code": "24m"},
        ).status_code
        == 401
    )
    assert (
        client.patch(
            f"/api/v1/signals/{uuid.uuid4()}/lifecycle",
            json={"new_state": "active"},
        ).status_code
        == 401
    )
