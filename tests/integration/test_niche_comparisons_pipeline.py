"""PostgreSQL integration tests for Phase 6.2.2 Niche Comparison persistence."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.niches.discovery import NicheScoringConfig
from mip.niches.service import create_and_persist_comparison
from mip.storage.base import utc_now
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheDiscoveryRunRecord,
)
from mip.storage.niches_repo import get_niche_comparison, list_niche_comparisons


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_2_2_comparison_snapshot_survives_source_deletion(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        run = NicheDiscoveryRunRecord(
            id=uuid.uuid4(),
            market_code="US",
            window_code="24m",
            status="succeeded",
            candidate_count=2,
            discovery_version="v1.0",
            scoring_version="v1.0",
            config_json=NicheScoringConfig().model_dump(mode="json"),
            created_at=utc_now(),
            completed_at=utc_now(),
        )
        c1 = NicheCandidateRecord(
            id=uuid.uuid4(),
            run_id=run.id,
            slug="alpha",
            title="Alpha",
            market_code="US",
            provider_code="sample_seed",
            metric_name="interest_index",
            metric_scale="relative_index",
            granularity="monthly",
            dominant_classification="Emerging",
            niche_score=85.0,
            confidence="HIGH",
            breadth_count=1,
            coverage_ratio=0.95,
            contains_synthetic_data=True,
            contains_real_data=False,
            data_origin="synthetic_only",
            missing_dimensions_json=["competition"],
            overlapping_niche_slugs_json=[],
            evidence_observation_ids_json=[],
            created_at=utc_now(),
        )
        c2 = NicheCandidateRecord(
            id=uuid.uuid4(),
            run_id=run.id,
            slug="beta",
            title="Beta",
            market_code="US",
            provider_code="sample_seed",
            metric_name="interest_index",
            metric_scale="relative_index",
            granularity="monthly",
            dominant_classification="Evergreen",
            niche_score=72.0,
            confidence="HIGH",
            breadth_count=1,
            coverage_ratio=0.95,
            contains_synthetic_data=False,
            contains_real_data=True,
            data_origin="real_only",
            missing_dimensions_json=["competition"],
            overlapping_niche_slugs_json=[],
            evidence_observation_ids_json=[],
            created_at=utc_now(),
        )
        session.add(run)
        await session.flush()
        session.add_all([c1, c2])
        await session.commit()

        comp = await create_and_persist_comparison(session, [c1.id, c2.id])
        await session.commit()
        comp_id = comp.id
        assert comp.compatibility_status == "comparable"
        assert comp.data_origin == "mixed"
        assert comp.winner_slug == "alpha"

        # Delete source discovery run (cascades to candidates)
        await session.execute(
            delete(NicheDiscoveryRunRecord).where(NicheDiscoveryRunRecord.id == run.id)
        )
        await session.commit()

        # Historical comparison snapshot must survive intact
        reloaded = await get_niche_comparison(session, comp_id)
        assert reloaded is not None
        assert reloaded.winner_slug == "alpha"
        assert reloaded.data_origin == "mixed"

        items = await list_niche_comparisons(session, data_origin="mixed", limit=10, offset=0)
        assert any(i.id == comp_id for i in items)
