"""Minimal Phase 1 worker entrypoint with DB heartbeat and graceful shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from mip.config.settings import Settings, get_settings
from mip.observability.logging import configure_logging, get_logger
from mip.storage.session import create_engine

logger = get_logger(__name__)


def write_heartbeat(path: str, timestamp: float | None = None) -> None:
    """Atomically write the UTC epoch heartbeat timestamp with 0600 permissions."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError(f"Refusing to write heartbeat to symlink: {path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".tmp")
    if tmp_path.is_symlink():
        raise ValueError(f"Refusing to write heartbeat temp file to symlink: {tmp_path}")
    ts = time.time() if timestamp is None else timestamp
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_path, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{ts:.3f}\n")
    except Exception:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.replace(tmp_path, target)


def remove_heartbeat(path: str) -> None:
    """Remove heartbeat file on clean shutdown (refuses symlinks)."""
    target = Path(path)
    if target.is_symlink():
        return
    with contextlib.suppress(FileNotFoundError):
        target.unlink()


async def ping_database(engine: AsyncEngine) -> bool:
    """Return True if PostgreSQL responds to SELECT 1."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("worker_db_ping_failed", exc_type=type(exc).__name__)
        return False


async def run_worker(settings: Settings, stop_event: asyncio.Event | None = None) -> None:
    """Run the Phase 1 worker heartbeat loop until stop_event is set."""
    configure_logging(log_level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
    shutdown_event = stop_event or asyncio.Event()
    engine = create_engine(settings)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

    logger.info("worker_started", heartbeat_path=settings.MIP_WORKER_HEARTBEAT_PATH)
    try:
        while not shutdown_event.is_set():
            if await ping_database(engine):
                write_heartbeat(settings.MIP_WORKER_HEARTBEAT_PATH)
            try:
                await asyncio.wait_for(
                    shutdown_event.wait(),
                    timeout=float(settings.MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS),
                )
            except TimeoutError:
                continue
    finally:
        remove_heartbeat(settings.MIP_WORKER_HEARTBEAT_PATH)
        await asyncio.wait_for(
            engine.dispose(),
            timeout=float(settings.MIP_WORKER_SHUTDOWN_TIMEOUT_SECONDS),
        )
        logger.info("worker_stopped")


def main() -> None:
    """CLI entrypoint for mip-worker."""
    settings = get_settings()
    asyncio.run(run_worker(settings))


if __name__ == "__main__":
    main()
