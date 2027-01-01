"""PostgreSQL integration tests for Phase 6.5.2 Opportunity Ranking persistence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mip.opportunities.service import generate_and_persist_ranking
from mip.storage.models.analytics import Topic
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheCandidateTopicRecord,
    NicheDiscoveryRunRecord,
)
from mip.storage.models.signals import DetectedSignalRecord
from mip.storage.opportunities_repo import get_ranking_snapshot, list_ranking_snapshots

pytestmark = pytest.mark.integration


def _db_url() -> str:
    raw = os.environ.get("TEST_DATABASE_ADMIN_URL") or os.environ.get("DATABASE_URL")
    if not raw:
        pytest.skip("No PostgreSQL test database URL configured.")
    return raw.replace("postgresql://", "postgresql+asyncpg://", 1)


async def test_phase6_5_2_end_to_end_and_concurrency() -> None:
    engine = create_async_engine(_db_url(), future=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    try:
        async with factory() as session:
            topic = Topic(
                id=uuid.uuid4(),
                slug=f"opp-topic-{uuid.uuid4().hex[:8]}",
                title="Opp Topic",
                description="Integration test topic",
            )
            run = NicheDiscoveryRunRecord(
                id=uuid.uuid4(),
                market_code="US",
                window_code="12m",
                status="succeeded",
                candidate_count=1,
                discovery_version="v1.0",
                scoring_version="v1.0",
                completed_at=now,
            )
            cand = NicheCandidateRecord(
                id=uuid.uuid4(),
                run_id=run.id,
                slug=f"opp-niche-{uuid.uuid4().hex[:8]}",
                title="Opp Niche",
                market_code="US",
                provider_code="sample_seed",
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
                dominant_classification="emerging",
                niche_score=82.5,
                confidence="HIGH",
                breadth_count=1,
                coverage_ratio=0.95,
                contains_synthetic_data=False,
                contains_real_data=True,
                data_origin="real_only",
            )
            member = NicheCandidateTopicRecord(
                niche_id=cand.id,
                topic_id=topic.id,
                topic_slug=topic.slug,
                topic_title=topic.title,
                role="core",
                weight=1.0,
            )
            sig = DetectedSignalRecord(
                id=uuid.uuid4(),
                signal_fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
                topic_id=topic.id,
                signal_type="emerging",
                lifecycle_state="active",
                provider_code="sample_seed",
                market_code="US",
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
                detection_version="v1.0",
                config_hash="0" * 64,
                confidence="HIGH",
                contains_synthetic_data=False,
                contains_real_data=True,
                data_origin="real_only",
                coverage_ratio=0.95,
                first_detected_at=now,
            )
            session.add_all([topic, run])
            await session.flush()
            session.add(cand)
            await session.flush()
            session.add_all([member, sig])
            await session.commit()
            cand_id = cand.id

        async def _run_once() -> uuid.UUID:
            async with factory() as s:
                rec, _ = await generate_and_persist_ranking(
                    s, niche_ids=[cand_id], actor="integration-test"
                )
                await s.commit()
                return rec.id

        # Concurrent identical runs must both succeed with distinct snapshot IDs
        id1, id2 = await asyncio.gather(_run_once(), _run_once())
        assert id1 != id2

        async with factory() as s:
            rec1 = await get_ranking_snapshot(s, id1)
            assert rec1 is not None
            canonical = json.dumps(rec1.result_json, sort_keys=True, separators=(",", ":"))
            independent_sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            assert rec1.result_checksum == independent_sha
            assert rec1.opportunity_count == 1
            assert rec1.data_origin == "real_only"
            listed = await list_ranking_snapshots(s, limit=5, offset=0)
            assert any(r.id == id1 for r in listed)
            assert any(r.id == id2 for r in listed)

            # Empty candidate list produces valid empty snapshot
            empty_rec, empty_res = await generate_and_persist_ranking(s, niche_ids=[])
            await s.commit()
            assert empty_rec.opportunity_count == 0
            assert empty_res.opportunities == []

        # Regression: a succeeded run with completed_at=NULL must NOT supersede a completed run.
        async with factory() as s:
            null_run = NicheDiscoveryRunRecord(
                id=uuid.uuid4(),
                market_code="US",
                window_code="12m",
                status="succeeded",
                candidate_count=1,
                discovery_version="v1.0",
                scoring_version="v1.0",
                completed_at=None,
            )
            null_cand = NicheCandidateRecord(
                id=uuid.uuid4(),
                run_id=null_run.id,
                slug=f"null-run-niche-{uuid.uuid4().hex[:8]}",
                title="Null Run Niche",
                market_code="US",
                provider_code="sample_seed",
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
                dominant_classification="emerging",
                niche_score=99.0,
                confidence="HIGH",
                breadth_count=1,
                coverage_ratio=0.95,
                contains_synthetic_data=False,
                contains_real_data=True,
                data_origin="real_only",
            )
            s.add(null_run)
            await s.flush()
            s.add(null_cand)
            await s.commit()
            null_cand_id = str(null_cand.id)

        async with factory() as s:
            default_rec, default_res = await generate_and_persist_ranking(s, niche_ids=None)
            await s.commit()
            selected_ids = {o.niche_id for o in default_res.opportunities}
            assert str(cand_id) in selected_ids
            assert null_cand_id not in selected_ids
            assert default_rec.opportunity_count == 1
    finally:
        await engine.dispose()
