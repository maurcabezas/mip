"""Unit tests for token-bucket rate limiter, backoff, and circuit breaker."""

from __future__ import annotations

import pytest

from mip.providers.resilience import (
    AsyncTokenBucket,
    CircuitBreaker,
    CircuitOpenError,
    compute_backoff_seconds,
)


@pytest.mark.asyncio
async def test_token_bucket_acquire() -> None:
    bucket = AsyncTokenBucket(rate_per_minute=600, capacity=2)
    await bucket.acquire()
    await bucket.acquire()


def test_backoff_honors_retry_after_and_caps() -> None:
    assert compute_backoff_seconds(0, retry_after_header="12") == 12.0
    assert compute_backoff_seconds(5, retry_after_header="999", max_seconds=30.0) == 30.0
    val = compute_backoff_seconds(1, base_seconds=1.0, max_seconds=10.0)
    assert 2.0 <= val <= 2.5


def test_circuit_breaker_trips_and_recovers() -> None:
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=60.0)
    cb.ensure_closed(now=100.0)
    assert cb.record_failure(now=100.0) is False
    assert cb.record_failure(now=101.0) is True
    with pytest.raises(CircuitOpenError):
        cb.ensure_closed(now=120.0)
    cb.ensure_closed(now=170.0)
    cb.record_success()
    assert cb.consecutive_failures == 0
