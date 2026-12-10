"""Unit tests for worker heartbeat freshness, permissions, and graceful shutdown."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mip.config.settings import Settings
from mip.worker.healthcheck import is_heartbeat_fresh
from mip.worker.healthcheck import main as healthcheck_main
from mip.worker.main import ping_database, remove_heartbeat, run_worker, write_heartbeat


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
