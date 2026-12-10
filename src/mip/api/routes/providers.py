"""Provider listing and health endpoints (ADR-013 protected)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from mip.api.schemas.ingestion import ProviderSummaryResponse
from mip.api.security import AuthContext, require_auth
from mip.ingestion.service import build_provider_registry

router = APIRouter(prefix="/api/v1/providers", tags=["providers"])


@router.get("", response_model=list[ProviderSummaryResponse])
async def list_providers(
    request: Request,
    _auth: AuthContext = Depends(require_auth),
) -> list[ProviderSummaryResponse]:
    """List registered providers, capabilities, and health."""
    registry = build_provider_registry(request.app.state.settings)
    items: list[ProviderSummaryResponse] = []
    for p in registry.list_all():
        health = await p.health_check()
        items.append(
            ProviderSummaryResponse(
                code=p.code,
                name=p.name,
                tier=p.capabilities.tier,
                is_enabled=True,
                capabilities=p.capabilities,
                health=health,
            )
        )
    return items


@router.get("/{code}/health", response_model=ProviderSummaryResponse)
async def get_provider_health(
    code: str,
    request: Request,
    _auth: AuthContext = Depends(require_auth),
) -> ProviderSummaryResponse:
    """Return health snapshot for a single provider."""
    registry = build_provider_registry(request.app.state.settings)
    provider = registry.get(code)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found.")
    health = await provider.health_check()
    return ProviderSummaryResponse(
        code=provider.code,
        name=provider.name,
        tier=provider.capabilities.tier,
        is_enabled=True,
        capabilities=provider.capabilities,
        health=health,
    )
