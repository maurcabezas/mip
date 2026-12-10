"""ADR-013 authentication enforcement for none, token, and reverse_proxy modes."""

from __future__ import annotations

import hmac
import ipaddress
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, Request

from mip.api.dependencies import get_app_settings
from mip.config.settings import Settings
from mip.observability.errors import AuthenticationError


@dataclass(frozen=True)
class AuthContext:
    """Authenticated caller identity."""

    actor: str
    auth_mode: Literal["none", "token", "reverse_proxy"]


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()


def _is_trusted_proxy_peer(request: Request, trusted_cidrs: list[str]) -> bool:
    if request.client is None or not request.client.host:
        return False
    try:
        peer_ip = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    return any(peer_ip in ipaddress.ip_network(cidr, strict=False) for cidr in trusted_cidrs)


def _verify_bearer(token: str | None, expected: str) -> bool:
    if token is None or not expected:
        return False
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


async def require_auth(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> AuthContext:
    """Enforce ADR-013 authentication across /api/v1/* endpoints."""
    if settings.MIP_AUTH_MODE == "none":
        return AuthContext(actor="local-anonymous", auth_mode="none")

    expected_token = (
        settings.MIP_API_AUTH_TOKEN.get_secret_value()
        if settings.MIP_API_AUTH_TOKEN is not None
        else ""
    )
    bearer_token = _extract_bearer_token(request)

    if settings.MIP_AUTH_MODE == "token":
        if _verify_bearer(bearer_token, expected_token):
            return AuthContext(actor="token-client", auth_mode="token")
        raise AuthenticationError("Invalid or missing Bearer token.")

    # MIP_AUTH_MODE == "reverse_proxy"
    # 1. Service-to-service / external API Bearer token path (e.g., Podlisto, future Dashboard)
    if _verify_bearer(bearer_token, expected_token):
        return AuthContext(actor="service-token", auth_mode="reverse_proxy")

    # 2. Trusted reverse-proxy identity header path (strictly requires trusted peer CIDR)
    if not _is_trusted_proxy_peer(request, settings.MIP_TRUSTED_PROXY_CIDRS):
        raise AuthenticationError("Untrusted proxy peer; identity headers rejected.")

    if settings.MIP_PROXY_SHARED_SECRET is not None:
        provided_secret = request.headers.get("X-MIP-Proxy-Secret", "")
        expected_secret = settings.MIP_PROXY_SHARED_SECRET.get_secret_value()
        if not hmac.compare_digest(
            provided_secret.encode("utf-8"),
            expected_secret.encode("utf-8"),
        ):
            raise AuthenticationError("Invalid proxy shared secret.")

    identity = request.headers.get(settings.MIP_TRUSTED_IDENTITY_HEADER, "").strip()
    if not identity:
        raise AuthenticationError("Missing trusted proxy identity header.")

    return AuthContext(actor=identity, auth_mode="reverse_proxy")
