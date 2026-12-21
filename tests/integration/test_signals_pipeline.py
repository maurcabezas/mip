"""PostgreSQL integration tests for Phase 6.4.2 Early Signal Persistence."""

from __future__ import annotations

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.signals.models import SignalDetectionConfig
from mip.signals.service import (
    SignalLifecycleConflictError,
    compute_config_hash,
    transition_signal_lifecycle,
)
from mip.storage.models.signals import DetectedSignalRecord
from mip.storage.signals_repo import (
    insert_signal_idempotent,
    list_signal_lifecycle_events,
)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_4_2_idempotency_lifecycle_audit_and_restrict(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    cfg = SignalDetectionConfig()
    cfg_hash = compute_config_hash(cfg)
    fp = "a" * 64

    async with session_factory() as session:
        # 1. Insert idempotently -> created=True + initial lifecycle event
        rec1, created1 = await insert_signal_idempotent(
            session,
            signal_fingerprint=fp,
            topic_id=None,
            signal_type="emerging",
            provider_code="sample_seed",
            market_code="US",
            metric_name="interest_index",
            metric_scale="relative_index",
            granularity="monthly",
            detection_version="v1.0",
            config_hash=cfg_hash,
            confidence="MEDIUM",
            contains_synthetic_data=True,
            contains_real_data=False,
            data_origin="synthetic_only",
            coverage_ratio=1.0,
            short_growth_pct=20.0,
            long_growth_pct=10.0,
            robust_z_score=1.2,
            seasonal_strength=None,
            evidence_observation_ids=["o1", "o2"],
            reasons=["Sustained positive growth."],
            config_json=cfg.model_dump(mode="json"),
            created_by="tester",
        )
        await session.commit()
        sig_id = rec1.id
        assert created1 is True

        # 2. Re-insert same fingerprint -> created=False, returns same record
        rec2, created2 = await insert_signal_idempotent(
            session,
            signal_fingerprint=fp,
            topic_id=None,
            signal_type="emerging",
            provider_code="sample_seed",
            market_code="US",
            metric_name="interest_index",
            metric_scale="relative_index",
            granularity="monthly",
            detection_version="v1.0",
            config_hash=cfg_hash,
            confidence="MEDIUM",
            contains_synthetic_data=True,
            contains_real_data=False,
            data_origin="synthetic_only",
            coverage_ratio=1.0,
            short_growth_pct=20.0,
            long_growth_pct=10.0,
            robust_z_score=1.2,
            seasonal_strength=None,
            evidence_observation_ids=["o1", "o2"],
            reasons=["Sustained positive growth."],
            config_json=cfg.model_dump(mode="json"),
            created_by="tester-2",
        )
        await session.commit()
        assert created2 is False
        assert rec2.id == sig_id

        # 3. Lifecycle transition -> audit event appended atomically
        updated = await transition_signal_lifecycle(
            session,
            signal_id=sig_id,
            new_state="resolved",
            actor="reviewer",
            reason="Verified.",
        )
        await session.commit()
        assert updated.lifecycle_state == "resolved"

        events = await list_signal_lifecycle_events(session, sig_id)
        assert len(events) == 2
        assert events[0].previous_state is None and events[0].new_state == "new"
        assert events[1].previous_state == "new" and events[1].new_state == "resolved"
        assert events[1].actor == "reviewer"

        # 4. Terminal state blocks further transitions
        with pytest.raises(SignalLifecycleConflictError):
            await transition_signal_lifecycle(
                session, signal_id=sig_id, new_state="active", actor="reviewer"
            )
        await session.rollback()

        # 5. ON DELETE RESTRICT prevents deleting signal with lifecycle events
        with pytest.raises(IntegrityError):
            await session.execute(
                delete(DetectedSignalRecord).where(DetectedSignalRecord.id == sig_id)
            )
            await session.flush()
        await session.rollback()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_4_2_concurrent_idempotent_insert(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    import asyncio

    cfg = SignalDetectionConfig()
    cfg_hash = compute_config_hash(cfg)
    fp = "b" * 64

    async def _worker(idx: int) -> tuple[str, bool]:
        async with session_factory() as s:
            rec, created = await insert_signal_idempotent(
                s,
                signal_fingerprint=fp,
                topic_id=None,
                signal_type="emerging",
                provider_code="sample_seed",
                market_code="US",
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
                detection_version="v1.0",
                config_hash=cfg_hash,
                confidence="MEDIUM",
                contains_synthetic_data=True,
                contains_real_data=False,
                data_origin="synthetic_only",
                coverage_ratio=1.0,
                short_growth_pct=20.0,
                long_growth_pct=10.0,
                robust_z_score=1.2,
                seasonal_strength=None,
                evidence_observation_ids=["o1", "o2"],
                reasons=["Sustained positive growth."],
                config_json=cfg.model_dump(mode="json"),
                created_by=f"worker-{idx}",
            )
            await s.commit()
            return str(rec.id), created

    results = await asyncio.gather(*[_worker(i) for i in range(4)])
    ids = {r[0] for r in results}
    created_flags = [r[1] for r in results]
    assert len(ids) == 1
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 3

    import uuid

    sig_id = uuid.UUID(next(iter(ids)))
    async with session_factory() as verify_session:
        events = await list_signal_lifecycle_events(verify_session, sig_id)
        assert len(events) == 1
        assert events[0].previous_state is None
        assert events[0].new_state == "new"
