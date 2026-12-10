"""Authentication verification endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from mip.api.schemas.common import AuthVerifyResponse
from mip.api.security import AuthContext, require_auth

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get("/verify", response_model=AuthVerifyResponse)
async def verify_auth(auth: AuthContext = Depends(require_auth)) -> AuthVerifyResponse:
    """Verify caller credentials under the active ADR-013 auth mode."""
    return AuthVerifyResponse(
        authenticated=True,
        auth_mode=auth.auth_mode,
        actor=auth.actor,
    )
