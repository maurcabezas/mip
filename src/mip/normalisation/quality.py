"""Ingestion quality gates for numerical observations and content evidence."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from mip.providers.base import NormalisedContentEvidenceRecord, NormalisedObservationRecord


@dataclass(frozen=True)
class QualityCheckResult:
    """Outcome of a single row-level quality gate."""

    passed: bool
    check_name: str
    reason: str | None = None


def validate_numerical_observation(
    record: NormalisedObservationRecord,
    *,
    now: datetime | None = None,
) -> QualityCheckResult:
    """Validate finite value, non-negative counts, UTC timestamp, and future-date bounds."""
    if not math.isfinite(record.value):
        return QualityCheckResult(False, "finite_value", "Observation value is NaN or infinite.")
    if record.metric_scale == "absolute_count" and record.value < 0:
        return QualityCheckResult(False, "non_negative_count", "Absolute count cannot be negative.")
    if not record.keyword.strip():
        return QualityCheckResult(False, "non_empty_keyword", "Keyword cannot be empty.")
    obs_utc = (
        record.observed_at.astimezone(UTC)
        if record.observed_at.tzinfo is not None
        else record.observed_at.replace(tzinfo=UTC)
    )
    current = now or datetime.now(UTC)
    if obs_utc > current + timedelta(hours=1):
        return QualityCheckResult(
            False, "future_timestamp", "observed_at cannot be more than 1 hour in the future."
        )
    return QualityCheckResult(True, "numerical_valid")


def validate_content_evidence(record: NormalisedContentEvidenceRecord) -> QualityCheckResult:
    """Validate RSS/Atom content evidence entry."""
    if not record.title.strip():
        return QualityCheckResult(False, "non_empty_title", "Content entry title is empty.")
    parsed = urlparse(record.canonical_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return QualityCheckResult(False, "valid_canonical_url", "Invalid canonical_url.")
    return QualityCheckResult(True, "content_valid")
