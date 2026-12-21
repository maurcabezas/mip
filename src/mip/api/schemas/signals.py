"""Pydantic schemas for Phase 6.4.2 Early Signal Persistence & API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from mip.signals.models import (
    ConfidenceLevel,
    DataOrigin,
    SignalDetectionConfig,
    SignalLifecycle,
    SignalType,
)


class DetectSignalsRequest(BaseModel):
    """Request payload to detect and persist signals for a topic and window."""

    topic_id: uuid.UUID
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "24m"
    market_code: str | None = Field(default=None, min_length=2, max_length=8)
    config: SignalDetectionConfig | None = None


class SignalLifecycleEventResponse(BaseModel):
    """Append-only lifecycle audit event."""

    id: uuid.UUID
    signal_id: uuid.UUID
    previous_state: str | None = None
    new_state: SignalLifecycle
    actor: str
    reason: str | None = None
    created_at: datetime


class DetectedSignalResponse(BaseModel):
    """Persisted detected signal snapshot."""

    id: uuid.UUID
    signal_fingerprint: str
    topic_id: uuid.UUID | None = None
    signal_type: SignalType
    lifecycle_state: SignalLifecycle
    provider_code: str
    market_code: str
    metric_name: str
    metric_scale: str
    granularity: str
    detection_version: str
    config_hash: str
    confidence: ConfidenceLevel
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: DataOrigin
    coverage_ratio: float
    short_growth_pct: float | None = None
    long_growth_pct: float | None = None
    robust_z_score: float | None = None
    seasonal_strength: float | None = None
    evidence_observation_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    config_json: dict[str, Any] = Field(default_factory=dict)
    created_by: str | None = None
    first_detected_at: datetime
    updated_at: datetime
    lifecycle_events: list[SignalLifecycleEventResponse] = Field(default_factory=list)


class TransitionLifecycleRequest(BaseModel):
    """Request payload for an allowed manual lifecycle transition."""

    new_state: SignalLifecycle
    reason: str | None = Field(default=None, max_length=1000)
