"""Unit tests for SSRF protection, IP pinning, redirects, and URL redaction."""

from __future__ import annotations

import asyncio
import ipaddress
import shutil
import socket
import ssl
import subprocess
from pathlib import Path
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
        "10.0.0.1",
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


def _generate_self_signed_cert(tmp_path: Path) -> tuple[Path, Path]:
    openssl = shutil.which("openssl")
    assert openssl is not None
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    subprocess.run(  # noqa: S603
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=pinned.example.test",
            "-addext",
            "subjectAltName=DNS:pinned.example.test",
        ],
        check=True,
        capture_output=True,
    )
    return cert_path, key_path


@pytest.mark.asyncio
async def test_ssrf_safe_fetch_real_tls_ip_pinning_sni_and_redirects(tmp_path: Path) -> None:
    cert_path, key_path = await asyncio.to_thread(_generate_self_signed_cert, tmp_path)

    recorded_sni: list[str] = []
    recorded_hosts: list[str] = []

    server_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    def on_sni(_sock: ssl.SSLObject, server_name: str, _ctx: ssl.SSLContext) -> int | None:
        recorded_sni.append(server_name)
        return None

    server_ssl.sni_callback = on_sni

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_head = await reader.readuntil(b"\r\n\r\n")
            lines = raw_head.decode("ascii", errors="replace").split("\r\n")
            path = lines[0].split(" ")[1]
            for line in lines[1:]:
                if line.lower().startswith("host:"):
                    recorded_hosts.append(line.split(":", 1)[1].strip())
            if path == "/redirect-ok":
                resp = (
                    b"HTTP/1.1 302 Found\r\n"
                    b"Location: /feed.xml\r\n"
                    b"Content-Length: 0\r\n"
                    b"Connection: close\r\n\r\n"
                )
            elif path == "/redirect-private":
                resp = (
                    b"HTTP/1.1 302 Found\r\n"
                    b"Location: https://169.254.169.254/latest\r\n"
                    b"Content-Length: 0\r\n"
                    b"Connection: close\r\n\r\n"
                )
            else:
                body = b"<rss/>"
                resp = (
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/xml\r\n"
                    + f"Content-Length: {len(body)}\r\n".encode("ascii")
                    + b"Connection: close\r\n\r\n"
                    + body
                )
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0, ssl=server_ssl)
    server_port = int(server.sockets[0].getsockname()[1])

    client_ssl = ssl.create_default_context(cafile=str(cert_path))
    real_validate = validate_and_resolve_url

    async def pinned_test_resolver(url: str, *, allow_http: bool = False) -> tuple[str, int, str]:
        if f"pinned.example.test:{server_port}" in url:
            return "pinned.example.test", server_port, "127.0.0.1"
        if f"wrong.example.test:{server_port}" in url:
            return "wrong.example.test", server_port, "127.0.0.1"
        return await real_validate(url, allow_http=allow_http)

    try:
        with patch("mip.providers.ssrf.validate_and_resolve_url", side_effect=pinned_test_resolver):
            res = await ssrf_safe_fetch(
                f"https://pinned.example.test:{server_port}/feed.xml", verify=client_ssl
            )
            assert res.status_code == 200
            assert res.body == b"<rss/>"
            assert recorded_sni[-1] == "pinned.example.test"
            assert recorded_hosts[-1] == f"pinned.example.test:{server_port}"

            with pytest.raises(httpx.ConnectError):
                await ssrf_safe_fetch(
                    f"https://wrong.example.test:{server_port}/feed.xml", verify=client_ssl
                )

            redir = await ssrf_safe_fetch(
                f"https://pinned.example.test:{server_port}/redirect-ok", verify=client_ssl
            )
            assert redir.status_code == 200
            assert redir.body == b"<rss/>"

            with pytest.raises(SSRFBlockedError, match="non-public IP"):
                await ssrf_safe_fetch(
                    f"https://pinned.example.test:{server_port}/redirect-private",
                    verify=client_ssl,
                )
    finally:
        server.close()
        await server.wait_closed()
