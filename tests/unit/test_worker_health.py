"""Unit tests for worker heartbeat freshness, permissions, and graceful shutdown."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mip.config.settings import Settings
from mip.worker.healthcheck import is_heartbeat_fresh
from mip.worker.healthcheck import main as healthcheck_main
from mip.worker.main import (
    ping_database,
    process_one_job,
    reap_stale_jobs_and_collections,
    remove_heartbeat,
    run_worker,
    write_heartbeat,
)


def test_heartbeat_freshness_and_corrupt_file(tmp_path: Path) -> None:
    hb = tmp_path / "hb"
    assert is_heartbeat_fresh(str(hb), max_age_seconds=45, now=1000.0) is False

    write_heartbeat(str(hb), timestamp=980.0)
    assert is_heartbeat_fresh(str(hb), max_age_seconds=45, now=1000.0) is True
    assert is_heartbeat_fresh(str(hb), max_age_seconds=45, now=1030.0) is False

    hb.write_text("not-a-float\n", encoding="utf-8")
    assert is_heartbeat_fresh(str(hb), max_age_seconds=45, now=1000.0) is False

    remove_heartbeat(str(hb))
    assert not hb.exists()


def test_heartbeat_permissions_and_symlink_protection(tmp_path: Path) -> None:
    hb = tmp_path / "secure_hb"
    write_heartbeat(str(hb), timestamp=1000.0)
    assert (hb.stat().st_mode & 0o777) == 0o600

    target = tmp_path / "real_target"
    target.write_text("999.0\n", encoding="utf-8")
    symlink_hb = tmp_path / "symlink_hb"
    symlink_hb.symlink_to(target)

    with pytest.raises(ValueError, match="symlink"):
        write_heartbeat(str(symlink_hb), timestamp=1000.0)

    tmp_hb = tmp_path / "tmp_symlink"
    tmp_hb.with_suffix(".tmp").symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        write_heartbeat(str(tmp_hb), timestamp=1000.0)

    assert is_heartbeat_fresh(str(symlink_hb), max_age_seconds=45, now=1000.0) is False
    remove_heartbeat(str(symlink_hb))
    assert symlink_hb.is_symlink()


def test_healthcheck_cli_exit_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hb = tmp_path / "cli_hb"
    monkeypatch.setenv("MIP_WORKER_HEARTBEAT_PATH", str(hb))
    monkeypatch.setenv("MIP_WORKER_HEARTBEAT_MAX_AGE_SECONDS", "45")
    assert healthcheck_main() == 1

    write_heartbeat(str(hb))
    assert healthcheck_main() == 0


@pytest.mark.asyncio
async def test_ping_database_success_and_failure() -> None:
    ok_conn = AsyncMock()
    ok_engine = MagicMock()

    @asynccontextmanager
    async def _ok_ctx() -> AsyncIterator[AsyncMock]:
        yield ok_conn

    ok_engine.connect.return_value = _ok_ctx()
    assert await ping_database(ok_engine) is True

    bad_engine = MagicMock()
    bad_engine.connect.side_effect = RuntimeError("db down")
    assert await ping_database(bad_engine) is False


@pytest.mark.asyncio
async def test_worker_writes_heartbeat_on_healthy_db_and_cleans_up_on_stop(tmp_path: Path) -> None:
    hb = tmp_path / "worker_hb_ok"
    settings = Settings(
        _env_file=None,
        MIP_WORKER_HEARTBEAT_PATH=str(hb),
        MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS=1,
    )
    stop_event = asyncio.Event()
    observed_exists: list[bool] = []

    async def trigger_stop() -> None:
        await asyncio.sleep(0.05)
        observed_exists.append(hb.exists())
        stop_event.set()

    with (
        patch("mip.worker.main.create_engine") as mock_engine_cls,
        patch("mip.worker.main.ping_database", new=AsyncMock(return_value=True)),
        patch("mip.worker.main.reap_stale_jobs_and_collections", new=AsyncMock(return_value=0)),
        patch("mip.worker.main.process_one_job", new=AsyncMock(return_value=False)),
    ):
        mock_engine_cls.return_value.dispose = AsyncMock()
        await asyncio.gather(run_worker(settings, stop_event=stop_event), trigger_stop())

    assert observed_exists == [True]
    assert not hb.exists()


@pytest.mark.asyncio
async def test_worker_skips_heartbeat_on_db_failure_and_cleans_up_on_stop(tmp_path: Path) -> None:
    hb = tmp_path / "worker_hb_fail"
    settings = Settings(
        _env_file=None,
        MIP_WORKER_HEARTBEAT_PATH=str(hb),
        MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS=1,
    )
    stop_event = asyncio.Event()

    async def trigger_stop() -> None:
        await asyncio.sleep(0.05)
        stop_event.set()

    with (
        patch("mip.worker.main.create_engine") as mock_engine_cls,
        patch("mip.worker.main.ping_database", new=AsyncMock(return_value=False)),
    ):
        mock_engine_cls.return_value.dispose = AsyncMock()
        await asyncio.gather(run_worker(settings, stop_event=stop_event), trigger_stop())

    assert not hb.exists()


@pytest.mark.asyncio
async def test_worker_drains_multiple_ready_jobs_without_heartbeat_sleep(tmp_path: Path) -> None:
    hb = tmp_path / "worker_hb_drain"
    settings = Settings(
        _env_file=None,
        MIP_WORKER_HEARTBEAT_PATH=str(hb),
        MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS=60,
    )
    stop_event = asyncio.Event()
    calls = 0

    async def _fake_process(*_args: object, **_kwargs: object) -> bool:
        nonlocal calls
        calls += 1
        if calls >= 3:
            stop_event.set()
            return False
        return True

    started = time.monotonic()
    with (
        patch("mip.worker.main.create_engine") as mock_engine_cls,
        patch("mip.worker.main.ping_database", new=AsyncMock(return_value=True)),
        patch("mip.worker.main.reap_stale_jobs_and_collections", new=AsyncMock(return_value=0)),
        patch("mip.worker.main.process_one_job", side_effect=_fake_process),
    ):
        mock_engine_cls.return_value.dispose = AsyncMock()
        await run_worker(settings, stop_event=stop_event)
    elapsed = time.monotonic() - started

    assert calls == 3
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_process_one_job_dispatch_and_failure_paths() -> None:
    session = AsyncMock()
    session.__aenter__.return_value = session
    session.__aexit__.return_value = None
    session_factory = MagicMock(return_value=session)
    registry = MagicMock()
    settings = Settings(_env_file=None)

    with patch("mip.worker.main.claim_next_job", new=AsyncMock(return_value=None)):
        assert (
            await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
            is False
        )

    anl_job = SimpleNamespace(
        id=uuid.uuid4(),
        job_type="run_analytics",
        payload_json={"topic_ids": [], "window_code": "12m"},
        attempts=1,
    )
    cls_job = SimpleNamespace(
        id=uuid.uuid4(),
        job_type="run_clustering",
        payload_json={},
        attempts=1,
    )
    bad_job = SimpleNamespace(
        id=uuid.uuid4(),
        job_type="unknown_type",
        payload_json={},
        attempts=1,
    )

    with (
        patch("mip.worker.main.claim_next_job", new=AsyncMock(return_value=anl_job)),
        patch("mip.worker.main.run_topic_analytics", new=AsyncMock()) as mock_anl,
        patch("mip.worker.main.complete_job", new=AsyncMock()) as mock_done,
    ):
        assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
        mock_anl.assert_awaited_once()
        mock_done.assert_awaited_once()

    with (
        patch("mip.worker.main.claim_next_job", new=AsyncMock(return_value=cls_job)),
        patch("mip.worker.main.run_semantic_clustering", new=AsyncMock()) as mock_cls,
        patch("mip.worker.main.complete_job", new=AsyncMock()),
    ):
        assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
        mock_cls.assert_awaited_once()

    with (
        patch("mip.worker.main.claim_next_job", new=AsyncMock(return_value=bad_job)),
        patch("mip.worker.main.fail_or_retry_job", new=AsyncMock()) as mock_fail,
    ):
        assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
        mock_fail.assert_awaited_once()

    collect_job = SimpleNamespace(
        id=uuid.uuid4(),
        job_type="collect_provider",
        payload_json={
            "provider_code": "sample_seed",
            "request": {"keywords": ["botanical"], "market_code": "US", "granularity": "monthly"},
        },
        attempts=1,
    )
    fake_provider = SimpleNamespace(code="sample_seed")
    registry.get.return_value = fake_provider
    db_prov = SimpleNamespace(id=uuid.uuid4())
    db_cjob = SimpleNamespace(id=uuid.uuid4())
    with (
        patch("mip.worker.main.claim_next_job", new=AsyncMock(return_value=collect_job)),
        patch("mip.worker.main.ensure_provider_registered", new=AsyncMock(return_value=db_prov)),
        patch("mip.worker.main.create_collection_job", new=AsyncMock(return_value=db_cjob)),
        patch(
            "mip.worker.main.run_provider_collection",
            new=AsyncMock(return_value=(db_cjob.id, SimpleNamespace())),
        ) as mock_collect,
        patch("mip.worker.main.complete_job", new=AsyncMock()) as mock_done,
    ):
        assert await process_one_job(session_factory, registry, worker_id="w1", settings=settings)
        mock_collect.assert_awaited_once()
        mock_done.assert_awaited_once()


@pytest.mark.asyncio
async def test_reap_stale_jobs_and_collections() -> None:
    session = AsyncMock()
    session.__aenter__.return_value = session
    session.__aexit__.return_value = None
    res = MagicMock()
    res.scalars.return_value.all.return_value = [uuid.uuid4()]
    session.execute.return_value = res
    session_factory = MagicMock(return_value=session)

    with (
        patch("mip.worker.main.reap_expired_leases", new=AsyncMock(return_value=1)),
        patch("mip.worker.main.fail_orphaned_collection_jobs", new=AsyncMock()) as mock_fail_col,
    ):
        reaped = await reap_stale_jobs_and_collections(session_factory)
    assert reaped == 1
    mock_fail_col.assert_awaited_once()
