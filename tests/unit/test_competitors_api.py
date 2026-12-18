"""Unit tests for Phase 6.3.2 Competitive Intelligence service and API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mip.api.dependencies import get_db_session
from mip.api.routes.competitors import router as competitors_router
from mip.api.security import require_auth
from mip.competitors.models import CompetitorIdentity
from mip.competitors.service import (
    CompetitorConflictError,
    CompetitorNotFoundError,
    append_observation,
    register_competitor,
)
from mip.storage.models.competitors import (
    CompetitorListingObservationRecord,
    CompetitorRecord,
)

_NOW = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)


def _comp_rec(
    *,
    identity_key: str = "etsy:id:123",
    match_kind: str = "platform_external_id",
    confirmed: bool = True,
    name: str = "Acme Prints",
) -> CompetitorRecord:
    return CompetitorRecord(
        id=uuid.uuid4(),
        identity_key=identity_key,
        match_kind=match_kind,
        confirmed_identity=confirmed,
        canonical_name=name,
        slug="acme-prints",
        platform_code="etsy",
        external_id="123" if match_kind == "platform_external_id" else None,
        normalized_domain=None,
        website_url=None,
        metadata_json={},
        created_at=_NOW,
        updated_at=_NOW,
    )


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(competitors_router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "test"}

    async def _fake_session() -> AsyncMock:  # type: ignore[misc]
        yield AsyncMock()

    app.dependency_overrides[get_db_session] = _fake_session
    return app


@pytest.mark.asyncio
async def test_register_competitor_conflict_and_potential_duplicate() -> None:
    session = AsyncMock()
    existing = _comp_rec()

    # Duplicate confirmed identity -> CompetitorConflictError
    with (
        patch(
            "mip.competitors.service.find_competitors_by_identity_key",
            new=AsyncMock(return_value=[existing]),
        ),
        pytest.raises(CompetitorConflictError, match="already exists"),
    ):
        await register_competitor(
            session,
            CompetitorIdentity(canonical_name="Acme", platform_code="etsy", external_id="123"),
        )

    # Name-only candidate -> allowed, returns potential_duplicates without merging
    name_existing = _comp_rec(
        identity_key="etsy:name:acme-prints",
        match_kind="name_candidate",
        confirmed=False,
    )
    name_new = _comp_rec(
        identity_key="etsy:name:acme-prints",
        match_kind="name_candidate",
        confirmed=False,
    )
    with (
        patch(
            "mip.competitors.service.find_competitors_by_identity_key",
            new=AsyncMock(return_value=[name_existing]),
        ),
        patch("mip.competitors.service.create_competitor", new=AsyncMock(return_value=name_new)),
    ):
        rec, dups = await register_competitor(
            session, CompetitorIdentity(canonical_name="Acme Prints", platform_code="etsy")
        )
    assert rec.id == name_new.id
    assert len(dups) == 1
    assert dups[0].id == name_existing.id


@pytest.mark.asyncio
async def test_append_observation_missing_competitor() -> None:
    session = AsyncMock()
    with (
        patch("mip.competitors.service.get_competitor", new=AsyncMock(return_value=None)),
        pytest.raises(CompetitorNotFoundError),
    ):
        await append_observation(
            session,
            uuid.uuid4(),
            observation_key="obs-1",
            external_listing_id="L1",
            title="Item",
            listing_url=None,
            category=None,
            attributes={},
            asking_price=Decimal("19.99"),
            currency="USD",
            price_type="asking",
            availability_status="in_stock",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="manual",
            source_ref="entry-1",
            is_synthetic=False,
        )


def test_competitors_api_routes() -> None:
    app = _build_app()
    client = TestClient(app)
    rec = _comp_rec()

    with patch(
        "mip.api.routes.competitors.register_competitor",
        new=AsyncMock(return_value=(rec, [])),
    ):
        resp = client.post(
            "/api/v1/competitors",
            json={"canonical_name": "Acme Prints", "platform_code": "etsy", "external_id": "123"},
        )
    assert resp.status_code == 201
    assert resp.json()["competitor"]["identity_key"] == "etsy:id:123"

    with patch(
        "mip.api.routes.competitors.register_competitor",
        new=AsyncMock(side_effect=CompetitorConflictError("dup")),
    ):
        resp_409 = client.post(
            "/api/v1/competitors",
            json={"canonical_name": "Acme Prints", "platform_code": "etsy", "external_id": "123"},
        )
    assert resp_409.status_code == 409

    obs_rec = CompetitorListingObservationRecord(
        id=uuid.uuid4(),
        observation_key="obs-1",
        competitor_id=rec.id,
        platform_code="etsy",
        external_listing_id="L1",
        title="Item 1",
        listing_url=None,
        category="Prints",
        attributes_json={},
        asking_price=Decimal("19.9900"),
        currency="USD",
        price_type="asking",
        availability_status="in_stock",
        observed_at=_NOW,
        collected_at=_NOW,
        source_type="manual",
        source_ref="r1",
        is_synthetic=False,
        created_at=_NOW,
    )
    with patch(
        "mip.api.routes.competitors.append_observation",
        new=AsyncMock(return_value=obs_rec),
    ):
        resp_obs = client.post(
            f"/api/v1/competitors/{rec.id}/observations",
            json={
                "observation_key": "obs-1",
                "title": "Item 1",
                "asking_price": "19.99",
                "currency": "USD",
                "observed_at": _NOW.isoformat(),
                "collected_at": _NOW.isoformat(),
                "source_type": "manual",
                "source_ref": "r1",
            },
        )
    assert resp_obs.status_code == 201
    assert Decimal(str(resp_obs.json()["asking_price"])) == Decimal("19.99")
