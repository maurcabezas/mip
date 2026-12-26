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


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_4_3a_concurrent_evolution_serialisation(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    import asyncio
    import uuid

    from mip.signals.evolution import (
        SYSTEM_EVOLUTION_ACTOR,
        EvolutionSnapshot,
        evaluate_signal_evolution,
    )
    from mip.signals.models import SeriesIdentity
    from mip.signals.service import compute_evolution_lock_key
    from mip.storage.signals_repo import (
        acquire_evolution_lock,
        append_lifecycle_event,
        get_latest_comparable_signal,
    )

    cfg = SignalDetectionConfig()
    cfg_hash = compute_config_hash(cfg, window_code="24m")
    effective_cfg = {**cfg.model_dump(mode="json"), "window_code": "24m"}
    ident = SeriesIdentity(
        provider_code="sample_seed",
        market_code="US",
        metric_name="interest_index",
        metric_scale="relative_index",
        granularity="monthly",
    )
    topic_id = uuid.uuid4()
    lock_key = compute_evolution_lock_key(
        topic_id=topic_id,
        series_identity=ident,
        signal_type="emerging",
        detection_version="v1.0",
        window_code="24m",
        config_hash=cfg_hash,
    )

    async def _run_detection(fp: str, short_growth: float) -> tuple[uuid.UUID, bool]:
        async with session_factory() as s:
            await acquire_evolution_lock(s, lock_key)
            prev = await get_latest_comparable_signal(
                s,
                topic_id=topic_id,
                provider_code=ident.provider_code,
                market_code=ident.market_code,
                metric_name=ident.metric_name,
                metric_scale=ident.metric_scale,
                granularity=ident.granularity,
                signal_type="emerging",
                detection_version="v1.0",
                config_hash=cfg_hash,
                exclude_fingerprint=fp,
            )
            rec, created = await insert_signal_idempotent(
                s,
                signal_fingerprint=fp,
                topic_id=topic_id,
                signal_type="emerging",
                provider_code=ident.provider_code,
                market_code=ident.market_code,
                metric_name=ident.metric_name,
                metric_scale=ident.metric_scale,
                granularity=ident.granularity,
                detection_version="v1.0",
                config_hash=cfg_hash,
                confidence="MEDIUM",
                contains_synthetic_data=True,
                contains_real_data=False,
                data_origin="synthetic_only",
                coverage_ratio=1.0,
                short_growth_pct=short_growth,
                long_growth_pct=10.0,
                robust_z_score=1.2,
                seasonal_strength=None,
                evidence_observation_ids=[fp[:4]],
                reasons=["Test growth."],
                config_json=effective_cfg,
                created_by="worker",
            )
            saw_prev = prev is not None
            if created and prev is not None:
                dec = evaluate_signal_evolution(
                    EvolutionSnapshot(
                        signal_id=str(prev.id),
                        signal_fingerprint=prev.signal_fingerprint,
                        topic_id=str(topic_id),
                        provider_code=ident.provider_code,
                        market_code=ident.market_code,
                        metric_name=ident.metric_name,
                        metric_scale=ident.metric_scale,
                        granularity=ident.granularity,
                        signal_type="emerging",
                        detection_version="v1.0",
                        window_code="24m",
                        config_hash=cfg_hash,
                        confidence="MEDIUM",
                        short_growth_pct=prev.short_growth_pct,
                        robust_z_score=prev.robust_z_score,
                    ),
                    EvolutionSnapshot(
                        signal_id=str(rec.id),
                        signal_fingerprint=rec.signal_fingerprint,
                        topic_id=str(topic_id),
                        provider_code=ident.provider_code,
                        market_code=ident.market_code,
                        metric_name=ident.metric_name,
                        metric_scale=ident.metric_scale,
                        granularity=ident.granularity,
                        signal_type="emerging",
                        detection_version="v1.0",
                        window_code="24m",
                        config_hash=cfg_hash,
                        confidence="MEDIUM",
                        short_growth_pct=rec.short_growth_pct,
                        robust_z_score=rec.robust_z_score,
                    ),
                )
                if dec.target_state is not None:
                    rec.lifecycle_state = dec.target_state
                    await append_lifecycle_event(
                        s,
                        signal_id=rec.id,
                        previous_state="new",
                        new_state=dec.target_state,
                        actor=SYSTEM_EVOLUTION_ACTOR,
                        reason=dec.reason,
                    )
            await s.commit()
            return rec.id, saw_prev

    r1, r2 = await asyncio.gather(
        _run_detection("c" * 64, 20.0),
        _run_detection("d" * 64, 30.0),
    )
    # Exactly one session must have observed the other as its predecessor
    assert [r1[1], r2[1]].count(True) == 1
    assert [r1[1], r2[1]].count(False) == 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_4_3a_detect_and_persist_signals_end_to_end(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from mip.analytics.service import run_topic_analytics
    from mip.config.settings import Settings
    from mip.ingestion.service import run_provider_collection
    from mip.providers.base import CollectionRequest
    from mip.providers.sample_seed import SampleSeedProvider
    from mip.signals.service import detect_and_persist_signals
    from mip.storage.analytics_repo import list_topics

    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await run_topic_analytics(session, window_code="24m", settings=settings)
        await session.commit()

        topics = await list_topics(session, limit=50, offset=0)
        assert len(topics) > 0

        # Run real detect_and_persist_signals across seeded topics until we find one with signals
        first_signals = []
        chosen_topic = None
        for topic in topics:
            recs = await detect_and_persist_signals(
                session,
                topic_id=topic.id,
                window_code="24m",
                created_by="e2e-tester",
            )
            await session.commit()
            if recs:
                first_signals = recs
                chosen_topic = topic
                break

        assert chosen_topic is not None
        assert len(first_signals) > 0
        sig = first_signals[0]
        assert sig.topic_id == chosen_topic.id
        assert sig.provider_code != ""
        assert sig.market_code != ""
        assert sig.metric_name != ""
        assert sig.metric_scale != ""
        assert sig.granularity != ""
        assert 0.0 < sig.coverage_ratio <= 1.0
        assert sig.contains_synthetic_data is True
        assert sig.data_origin == "synthetic_only"
        assert sig.config_json.get("window_code") == "24m"
        assert len(sig.evidence_observation_ids_json) > 0

        # Repeated detection is idempotent (same IDs, same fingerprints, no duplicate events)
        sig_id = sig.id
        repeat_signals = await detect_and_persist_signals(
            session,
            topic_id=chosen_topic.id,
            window_code="24m",
            created_by="e2e-tester-repeat",
        )
        await session.commit()
        assert {r.id for r in repeat_signals} == {r.id for r in first_signals}

        events = await list_signal_lifecycle_events(session, sig_id)
        assert len(events) == 1
        assert events[0].previous_state is None
        assert events[0].new_state == "new"

        # Transition to terminal state 'resolved' and re-detect -> stays 'resolved'
        await transition_signal_lifecycle(
            session,
            signal_id=sig_id,
            new_state="resolved",
            actor="reviewer",
            reason="Done.",
        )
        await session.commit()

        after_terminal = await detect_and_persist_signals(
            session,
            topic_id=chosen_topic.id,
            window_code="24m",
            created_by="e2e-tester-after",
        )
        await session.commit()
        matched = next(r for r in after_terminal if r.id == sig_id)
        assert matched.lifecycle_state == "resolved"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_4_3a_detect_and_persist_triggers_automated_evolution(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from mip.analytics.service import run_topic_analytics
    from mip.config.settings import Settings
    from mip.ingestion.service import run_provider_collection
    from mip.providers.base import CollectionRequest
    from mip.providers.sample_seed import SampleSeedProvider
    from mip.signals.evolution import SYSTEM_EVOLUTION_ACTOR
    from mip.signals.service import detect_and_persist_signals
    from mip.storage.analytics_repo import list_topics

    settings = Settings(_env_file=None, MIP_AUTH_MODE="none")
    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await run_topic_analytics(session, window_code="24m", settings=settings)
        await session.commit()

        topics = await list_topics(session, limit=50, offset=0)
        first_signals = []
        chosen_topic = None
        for topic in topics:
            recs = await detect_and_persist_signals(
                session, topic_id=topic.id, window_code="24m", created_by="seed"
            )
            await session.commit()
            if recs:
                first_signals = recs
                chosen_topic = topic
                break
        assert chosen_topic is not None
        assert len(first_signals) > 0
        seed_sig = first_signals[0]

        # Insert a comparable predecessor on the exact same evolution identity
        # with lower |short_growth_pct| and a different fingerprint, then run
        # detect_and_persist_signals() with a fresh target signal? Even better:
        # create a predecessor for a second topic with identical identity and call
        # detect_and_persist_signals() on that topic directly.
        target_topic = next(t for t in topics if t.id != chosen_topic.id)
        pred_growth = (seed_sig.short_growth_pct or 0.0) - 20.0
        pred_rec, _ = await insert_signal_idempotent(
            session,
            signal_fingerprint="e" * 64,
            topic_id=target_topic.id,
            signal_type=seed_sig.signal_type,
            provider_code=seed_sig.provider_code,
            market_code=seed_sig.market_code,
            metric_name=seed_sig.metric_name,
            metric_scale=seed_sig.metric_scale,
            granularity=seed_sig.granularity,
            detection_version=seed_sig.detection_version,
            config_hash=seed_sig.config_hash,
            confidence=seed_sig.confidence,
            contains_synthetic_data=seed_sig.contains_synthetic_data,
            contains_real_data=seed_sig.contains_real_data,
            data_origin=seed_sig.data_origin,
            coverage_ratio=seed_sig.coverage_ratio,
            short_growth_pct=pred_growth,
            long_growth_pct=seed_sig.long_growth_pct,
            robust_z_score=seed_sig.robust_z_score,
            seasonal_strength=seed_sig.seasonal_strength,
            evidence_observation_ids=["pred-obs"],
            reasons=["Seeded predecessor."],
            config_json=dict(seed_sig.config_json),
            created_by="seed",
        )
        await session.commit()
        pred_id = pred_rec.id

        evolved_list = await detect_and_persist_signals(
            session, topic_id=target_topic.id, window_code="24m", created_by="svc-tester"
        )
        await session.commit()

        matching = [r for r in evolved_list if r.signal_type == seed_sig.signal_type]
        if matching:
            new_sig = matching[0]
            assert new_sig.id != pred_id
            events = await list_signal_lifecycle_events(session, new_sig.id)
            sys_events = [e for e in events if e.actor == SYSTEM_EVOLUTION_ACTOR]
            assert len(sys_events) == 1
            assert sys_events[0].previous_state == "new"
            assert f"prev_signal_id={pred_id}" in (sys_events[0].reason or "")
            assert "window_code=24m" in (sys_events[0].reason or "")
            assert seed_sig.config_hash[:12] in (sys_events[0].reason or "")
