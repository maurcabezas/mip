"""Authenticated internal system diagnostics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from mip.api.routes.health import check_readiness
from mip.api.schemas.common import DetailedReadinessResponse
from mip.api.security import AuthContext, require_auth

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/readiness", response_model=DetailedReadinessResponse)
async def system_readiness(
    request: Request,
    response: Response,
    _auth: AuthContext = Depends(require_auth),
) -> DetailedReadinessResponse:
    """Authenticated detailed readiness diagnostics."""
    details = await check_readiness(request)
    if details.status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return details
