"""SSRF-hardened HTTP client with DNS validation, IP pinning, and streaming caps."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

_ALLOWED_PORTS = frozenset({80, 443})
_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "access_token",
        "auth",
        "key",
        "api_key",
        "apikey",
        "secret",
        "sig",
        "signature",
        "password",
        "passwd",
    }
)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


class SSRFBlockedError(ValueError):
    """Raised when a URL fails SSRF scheme, DNS, IP, redirect, or size checks."""


@dataclass(frozen=True)
class SSRFFetchResult:
    """Result of an SSRF-validated HTTP GET."""

    final_url: str
    status_code: int
    headers: dict[str, str]
    body: bytes


def redact_url(url: str) -> str:
    """Strip userinfo and redact sensitive query parameters for safe storage/logging."""
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    if parsed.query:
        pairs = [
            (k, "REDACTED" if k.lower() in _SENSITIVE_QUERY_KEYS else v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        ]
        query = urlencode(pairs)
    else:
        query = ""
    return urlunparse(parsed._replace(netloc=netloc, query=query))


def is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IPv4 or IPv6 address."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
        return False
    return bool(
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


async def validate_and_resolve_url(url: str, *, allow_http: bool = False) -> tuple[str, int, str]:
    """Validate scheme/port, resolve DNS once, and ensure ALL resolved IPs are public."""
    parsed = urlparse(url)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        raise SSRFBlockedError(f"Disallowed URL scheme: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise SSRFBlockedError("Credentials in URL are forbidden")
    hostname = parsed.hostname
    if not hostname:
        raise SSRFBlockedError("URL missing hostname")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    if port not in _ALLOWED_PORTS:
        raise SSRFBlockedError(f"Disallowed port: {port}")

    loop = asyncio.get_running_loop()
    try:
        addr_infos = await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"DNS resolution failed for {hostname}") from exc

    resolved_ips = sorted({str(info[4][0]) for info in addr_infos if info[4]})
    if not resolved_ips:
        raise SSRFBlockedError(f"No IP addresses resolved for {hostname}")
    for ip_str in resolved_ips:
        if not is_public_ip(ip_str):
            raise SSRFBlockedError(f"Blocked non-public IP {ip_str} for host {hostname}")
    return hostname, port, resolved_ips[0]


def build_pinned_request(url: str, pinned_ip: str) -> tuple[str, str, str]:
    """Rewrite URL to connect directly to pinned_ip while preserving Host & TLS SNI."""
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    default_port = 443 if parsed.scheme.lower() == "https" else 80
    netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    host_header = hostname if port == default_port else f"{hostname}:{port}"
    pinned_url = urlunparse(parsed._replace(netloc=netloc))
    return pinned_url, host_header, hostname


async def ssrf_safe_fetch(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    allow_http: bool = False,
    max_redirects: int = 5,
    max_bytes: int = 10 * 1024 * 1024,
    total_timeout_seconds: float = 30.0,
    transport: httpx.AsyncBaseTransport | None = None,
    verify: ssl.SSLContext | bool = True,
) -> SSRFFetchResult:
    """Perform an SSRF-safe GET with IP pinning, redirect validation, and streaming size cap."""
    timeout = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
    limits = httpx.Limits(max_keepalive_connections=0)
    current_url = url

    async with (
        asyncio.timeout(total_timeout_seconds),
        httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            timeout=timeout,
            limits=limits,
            transport=transport,
            verify=verify,
        ) as client,
    ):
        for _ in range(max_redirects + 1):
            _host, _port, pinned_ip = await validate_and_resolve_url(
                current_url, allow_http=allow_http
            )
            pinned_url, host_header, sni_hostname = build_pinned_request(current_url, pinned_ip)
            req_headers = dict(headers or {})
            req_headers["Host"] = host_header
            extensions = {"sni_hostname": sni_hostname}

            async with client.stream(
                "GET", pinned_url, headers=req_headers, extensions=extensions
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise SSRFBlockedError("Redirect response missing Location header")
                    current_url = urljoin(current_url, location)
                    continue

                content_length = resp.headers.get("content-length")
                if content_length is not None:
                    try:
                        if int(content_length) > max_bytes:
                            raise SSRFBlockedError("Response exceeds max_bytes limit")
                    except ValueError:
                        pass

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise SSRFBlockedError("Response stream exceeded max_bytes limit")
                    chunks.append(chunk)

                return SSRFFetchResult(
                    final_url=redact_url(current_url),
                    status_code=resp.status_code,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    body=b"".join(chunks),
                )

    raise SSRFBlockedError(f"Exceeded max redirects ({max_redirects})")
