"""Docker healthcheck CLI verifying worker heartbeat freshness."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path


def is_heartbeat_fresh(path: str, max_age_seconds: int, now: float | None = None) -> bool:
    """Return True only if heartbeat is a regular non-symlink file within max_age_seconds."""
    target = Path(path)
    if target.is_symlink() or not target.is_file():
        return False
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            ts = float(handle.read().strip())
    except (ValueError, OSError):
        return False
    current = time.time() if now is None else now
    return (current - ts) <= float(max_age_seconds)


def main() -> int:
    """Exit 0 when heartbeat is fresh, 1 when missing, symlinked, or stale."""
    default_path = str(Path(tempfile.gettempdir()) / "mip_worker_heartbeat")
    path = os.getenv("MIP_WORKER_HEARTBEAT_PATH", default_path)
    max_age = int(os.getenv("MIP_WORKER_HEARTBEAT_MAX_AGE_SECONDS", "45"))
    return 0 if is_heartbeat_fresh(path, max_age) else 1


if __name__ == "__main__":
    sys.exit(main())
