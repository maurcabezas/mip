"""Shared API response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Minimal public liveness response."""

    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    """Opaque public readiness response (no internal infrastructure details)."""

    status: Literal["ready", "unavailable"]


class DetailedReadinessResponse(BaseModel):
    """Authenticated internal readiness diagnostics."""

    status: Literal["ready", "unavailable"]
    database: Literal["ok", "unavailable"]
    pgvector: Literal["ok", "unavailable"]
    migrations: Literal["ok", "pending", "unavailable"]


class AuthVerifyResponse(BaseModel):
    """Authenticated caller verification response."""

    authenticated: bool = True
    auth_mode: Literal["none", "token", "reverse_proxy"]
    actor: str


class ErrorResponse(BaseModel):
    """Standardized error envelope."""

    error_code: str
    message: str
    request_id: str | None = None
