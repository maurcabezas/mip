"""PostgreSQL integration tests for Phase 6.3.4.2 Landscape Snapshots."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.competitors.models import CompetitorIdentity
from mip.competitors.service import (
    append_observation,
    create_and_persist_landscape_snapshot,
    register_competitor,
)
from mip.storage.competitors_repo import get_landscape_snapshot, list_landscape_snapshots

_NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_3_4_2_landscape_snapshot_persistence(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        comp, _ = await register_competitor(
            session,
            CompetitorIdentity(canonical_name="Acme", platform_code="etsy", external_id="land-1"),
        )
        await session.commit()
        comp_id = comp.id

        obs = await append_observation(
            session,
            comp_id,
            observation_key="land-obs-1",
            external_listing_id="L1",
            title="Tee",
            listing_url=None,
            category="Apparel",
            attributes={},
            asking_price=Decimal("22.5000"),
            currency="USD",
            price_type="asking",
            availability_status="in_stock",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="csv_import",
            source_ref="csv:imp-123:row:2",
            is_synthetic=True,
        )
        await session.commit()
        obs_id = obs.id

        snap = await create_and_persist_landscape_snapshot(
            session,
            platform_code="etsy",
            category="Apparel",
            created_by="tester",
        )
        await session.commit()
        snap_id = snap.id

        assert snap.competitor_count == 1
        assert snap.observation_count == 1
        assert snap.data_origin == "synthetic_only"
        assert snap.contains_synthetic_data is True
        assert str(comp_id) in snap.source_competitor_ids_json
        assert str(obs_id) in snap.source_observation_ids_json
        assert "imp-123" in snap.source_import_ids_json
        assert len(snap.result_checksum_sha256) == 64

        reloaded = await get_landscape_snapshot(session, snap_id)
        assert reloaded is not None
        assert reloaded.result_checksum_sha256 == snap.result_checksum_sha256

        items = await list_landscape_snapshots(
            session, platform_code="etsy", data_origin="synthetic_only"
        )
        assert any(i.id == snap_id for i in items)
