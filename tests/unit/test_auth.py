"""Unit tests for ADR-013 authentication modes and reverse-proxy anti-spoofing."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.config.settings import Settings


@pytest.mark.asyncio
async def test_localhost_none_mode_allows_verify() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="http://localhost:8000",
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/auth/verify")
    assert resp.status_code == 200
    assert resp.json()["auth_mode"] == "none"


@pytest.mark.asyncio
async def test_token_mode_enforces_bearer_and_hides_docs_in_lan() -> None:
    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.get("/api/v1/auth/verify")
        bad = await client.get("/api/v1/auth/verify", headers={"Authorization": "Bearer wrong"})
        ok = await client.get(
            "/api/v1/auth/verify",
            headers={"Authorization": f"Bearer {'t' * 32}"},
        )
        docs = await client.get("/docs")

    assert unauth.status_code == 401
    assert bad.status_code == 401
    assert ok.status_code == 200
    assert ok.json()["actor"] == "token-client"
    assert docs.status_code == 404


@pytest.mark.asyncio
async def test_reverse_proxy_rejects_spoofed_header_from_untrusted_peer() -> None:
    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_API_AUTH_TOKEN="t" * 32,
        MIP_TRUSTED_PROXY_CIDRS=["10.10.0.1/32"],
        MIP_TRUSTED_IDENTITY_HEADER="Remote-User",
    )
    app = create_app(settings)
    transport = ASGITransport(app=app, client=("192.168.1.50", 12345))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        spoofed = await client.get("/api/v1/auth/verify", headers={"Remote-User": "admin"})
        service_ok = await client.get(
            "/api/v1/auth/verify",
            headers={"Authorization": f"Bearer {'t' * 32}"},
        )
    assert spoofed.status_code == 401
    assert service_ok.status_code == 200
    assert service_ok.json()["actor"] == "service-token"


@pytest.mark.asyncio
async def test_reverse_proxy_accepts_trusted_peer_with_shared_secret() -> None:
    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_API_AUTH_TOKEN="t" * 32,
        MIP_TRUSTED_PROXY_CIDRS=["10.10.0.1/32"],
        MIP_TRUSTED_IDENTITY_HEADER="Remote-User",
        MIP_PROXY_SHARED_SECRET="proxy-secret-value",
    )
    app = create_app(settings)
    transport = ASGITransport(app=app, client=("10.10.0.1", 54321))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing_secret = await client.get("/api/v1/auth/verify", headers={"Remote-User": "elena"})
        valid = await client.get(
            "/api/v1/auth/verify",
            headers={"Remote-User": "elena", "X-MIP-Proxy-Secret": "proxy-secret-value"},
        )
    assert missing_secret.status_code == 401
    assert valid.status_code == 200
    assert valid.json() == {"authenticated": True, "auth_mode": "reverse_proxy", "actor": "elena"}


@pytest.mark.asyncio
async def test_reverse_proxy_multi_cidr_ipv4_subnet_ipv6_and_missing_header() -> None:
    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_API_AUTH_TOKEN="t" * 32,
        MIP_TRUSTED_PROXY_CIDRS=["10.10.0.0/24", "::1/128"],
        MIP_TRUSTED_IDENTITY_HEADER="Remote-User",
    )
    app = create_app(settings)

    async with AsyncClient(
        transport=ASGITransport(app=app, client=("10.10.0.42", 1111)),
        base_url="http://test",
    ) as client_v4:
        ok_v4 = await client_v4.get("/api/v1/auth/verify", headers={"Remote-User": "alice"})
        missing_hdr = await client_v4.get("/api/v1/auth/verify")

    async with AsyncClient(
        transport=ASGITransport(app=app, client=("::1", 2222)),
        base_url="http://test",
    ) as client_v6:
        ok_v6 = await client_v6.get("/api/v1/auth/verify", headers={"Remote-User": "bob"})

    async with AsyncClient(
        transport=ASGITransport(app=app, client=("10.10.1.5", 3333)),
        base_url="http://test",
    ) as client_outside:
        rejected = await client_outside.get("/api/v1/auth/verify", headers={"Remote-User": "eve"})

    assert ok_v4.status_code == 200
    assert ok_v4.json()["actor"] == "alice"
    assert missing_hdr.status_code == 401
    assert ok_v6.status_code == 200
    assert ok_v6.json()["actor"] == "bob"
    assert rejected.status_code == 401
