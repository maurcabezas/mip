"""Unit tests for SSRF protection, IP pinning, redirects, and URL redaction."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from mip.providers.ssrf import (
    SSRFBlockedError,
    build_pinned_request,
    is_public_ip,
    redact_url,
    ssrf_safe_fetch,
    validate_and_resolve_url,
)


def test_is_public_ip_rejects_private_loopback_link_local_cgnat_and_mapped() -> None:
    assert is_public_ip("93.184.216.34") is True
    assert is_public_ip("2606:2800:220:1:248:1893:25c8:1946") is True

    for blocked in (
        "127.0.0.1",
        "10.0.1.36",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        str(ipaddress.IPv4Address(0)),
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
    ):
        assert is_public_ip(blocked) is False, f"Expected {blocked} to be blocked"


def test_redact_url_strips_userinfo_and_sensitive_query_params() -> None:
    cleaned = redact_url("https://user:pass@example.com/feed.xml?token=abc&page=2&api_key=xyz")
    assert "user" not in cleaned
    assert "pass" not in cleaned
    assert "abc" not in cleaned
    assert "xyz" not in cleaned
    assert "page=2" in cleaned
    assert "token=REDACTED" in cleaned


def test_build_pinned_request_sets_ip_destination_host_and_sni() -> None:
    pinned_url, host_header, sni = build_pinned_request(
        "https://feeds.example.com/rss.xml", "93.184.216.34"
    )
    assert pinned_url == "https://93.184.216.34/rss.xml"
    assert host_header == "feeds.example.com"
    assert sni == "feeds.example.com"


@pytest.mark.asyncio
async def test_validate_and_resolve_url_rejects_mixed_dns_and_failures() -> None:
    with pytest.raises(SSRFBlockedError, match="scheme"):
        await validate_and_resolve_url("file:///etc/passwd")

    with pytest.raises(SSRFBlockedError, match="port"):
        await validate_and_resolve_url("https://example.com:8443/feed.xml")

    mixed = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
    ]
    with (
        patch.object(asyncio.get_running_loop(), "getaddrinfo", new=AsyncMock(return_value=mixed)),
        pytest.raises(SSRFBlockedError, match="non-public IP"),
    ):
        await validate_and_resolve_url("https://rebind.example.com/feed.xml")


@pytest.mark.asyncio
async def test_ssrf_safe_fetch_pins_ip_blocks_unsafe_redirect_and_enforces_size() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if str(request.url).endswith("/redirect-meta"):
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest"})
        if str(request.url).endswith("/big"):
            return httpx.Response(200, content=b"x" * 2048)
        return httpx.Response(200, content=b"<rss/>")

    transport = httpx.MockTransport(handler)
    public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch.object(
        asyncio.get_running_loop(), "getaddrinfo", new=AsyncMock(return_value=public_dns)
    ):
        res = await ssrf_safe_fetch("https://example.com/feed.xml", transport=transport)
        assert res.status_code == 200
        assert captured[0].url.host == "93.184.216.34"
        assert captured[0].headers["Host"] == "example.com"
        assert captured[0].extensions["sni_hostname"] == "example.com"

        with pytest.raises(SSRFBlockedError, match="max_bytes"):
            await ssrf_safe_fetch("https://example.com/big", max_bytes=512, transport=transport)

        with pytest.raises(SSRFBlockedError, match="scheme"):
            await ssrf_safe_fetch(
                "https://example.com/redirect-meta", allow_http=False, transport=transport
            )
