"""Pydantic schemas for Phase 5.4 AI Intelligence API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class GenerateIntelligenceRequest(BaseModel):
    """Request payload to enqueue an AI intelligence generation job."""

    source_report_id: uuid.UUID
    prompt_version: str = Field(default="v1.0", max_length=16)


class GenerateIntelligenceResponse(BaseModel):
    """202 Accepted response when an AI intelligence job is enqueued."""

    intelligence_id: uuid.UUID
    background_job_id: uuid.UUID | None = None
    status: str


class AIIntelligenceResponse(BaseModel):
    """Persisted AI intelligence report with grounding and approval metadata."""

    id: uuid.UUID
    source_report_id: uuid.UUID
    background_job_id: uuid.UUID | None = None
    provider: str
    model_name: str | None = None
    prompt_version: str
    status: Literal[
        "pending",
        "running",
        "succeeded",
        "needs_review",
        "provider_disabled",
        "provider_unavailable",
        "failed",
    ]
    grounding_status: Literal["passed", "failed", "not_run"]
    grounding_passed: bool
    grounding_issues: list[str] = Field(default_factory=list)
    verification_history: list[dict[str, Any]] = Field(default_factory=list)
    intelligence: dict[str, Any] | None = None
    token_usage: dict[str, Any] | None = None
    latency_ms: float | None = None
    error_message: str | None = None
    approval_status: Literal["pending", "approved", "rejected"]
    approved_by: str | None = None
    approved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
