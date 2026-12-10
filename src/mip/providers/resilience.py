"""Async token-bucket rate limiter, Retry-After backoff, and circuit breaker."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass


class CircuitOpenError(RuntimeError):
    """Raised when a provider circuit breaker is open."""


class AsyncTokenBucket:
    """Async token-bucket rate limiter."""

    def __init__(self, rate_per_minute: int, capacity: int | None = None) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate_per_minute must be positive")
        self.rate_per_second = float(rate_per_minute) / 60.0
        self.capacity = float(capacity if capacity is not None else max(1, rate_per_minute))
        self._tokens = self.capacity
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until one token is available."""
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self._last_refill
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_second)
                self._last_refill = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                wait_seconds = (1.0 - self._tokens) / self.rate_per_second
            await asyncio.sleep(wait_seconds)


def compute_backoff_seconds(
    attempt: int,
    *,
    retry_after_header: str | None = None,
    base_seconds: float = 1.0,
    max_seconds: float = 60.0,
) -> float:
    """Compute bounded exponential backoff honoring numeric Retry-After headers."""
    if retry_after_header is not None:
        try:
            parsed = float(retry_after_header.strip())
            if parsed >= 0:
                return min(parsed, max_seconds)
        except ValueError:
            pass
    exp = min(max_seconds, base_seconds * (2 ** max(attempt, 0)))
    jitter = random.uniform(0.0, min(1.0, exp * 0.25))  # noqa: S311
    return float(min(max_seconds, exp + jitter))


@dataclass
class CircuitBreaker:
    """Simple consecutive-failure circuit breaker."""

    failure_threshold: int = 5
    recovery_timeout_seconds: float = 120.0
    consecutive_failures: int = 0
    opened_at: float | None = None

    def ensure_closed(self, now: float | None = None) -> None:
        """Raise CircuitOpenError if circuit is open and recovery window has not elapsed."""
        if self.opened_at is None:
            return
        current = time.monotonic() if now is None else now
        if (current - self.opened_at) >= self.recovery_timeout_seconds:
            self.opened_at = None
            return
        raise CircuitOpenError("Provider circuit breaker is open.")

    def record_success(self) -> None:
        """Reset failure counters on success."""
        self.consecutive_failures = 0
        self.opened_at = None

    def record_failure(self, now: float | None = None) -> bool:
        """Record failure; returns True if circuit just tripped open."""
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.opened_at = time.monotonic() if now is None else now
            return True
        return False
