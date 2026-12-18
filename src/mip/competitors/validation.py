"""Pure validation and normalisation helpers for Phase 6.3.1 Competitive Intelligence."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

_ISO_4217_RE = re.compile(r"^[A-Z]{3}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_FORBIDDEN_KEY_PARTS = (
    "api_key",
    "apikey",
    "password",
    "token",
    "secret",
    "authorization",
    "cookie",
    "credential",
)


def normalize_platform_code(value: str) -> str:
    """Normalise a platform code to lowercase stripped text."""
    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("platform_code must not be empty.")
    return cleaned


def slugify_name(value: str) -> str:
    """Deterministically slugify a competitor name."""
    cleaned = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    if not cleaned:
        raise ValueError("canonical_name must contain at least one alphanumeric character.")
    return cleaned


def normalize_domain(domain: str | None) -> str | None:
    """Normalise a domain name (lowercase, strip leading www. and trailing dot)."""
    if domain is None:
        return None
    cleaned = domain.strip().lower().rstrip(".")
    if not cleaned:
        return None
    if cleaned.startswith("www."):
        cleaned = cleaned[4:]
    if "://" in cleaned or "/" in cleaned or " " in cleaned or ":" in cleaned:
        raise ValueError(f"Invalid domain format: {domain!r}")
    return cleaned


def validate_url(url: str | None) -> str | None:
    """Validate that a supplied URL uses http or https with a non-empty host."""
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Malformed URL (must be http/https with host): {url!r}")
    return cleaned


def validate_iso_currency(currency: str | None) -> str | None:
    """Validate a 3-letter uppercase ISO-4217 currency code."""
    if currency is None:
        return None
    cleaned = currency.strip().upper()
    if not _ISO_4217_RE.match(cleaned):
        raise ValueError(f"Invalid ISO-4217 currency code: {currency!r}")
    return cleaned


def validate_finite_non_negative_price(price: float | None) -> float | None:
    """Validate that a supplied price is finite and non-negative."""
    if price is None:
        return None
    if not math.isfinite(price) or price < 0.0:
        raise ValueError(f"Price must be finite and non-negative: {price!r}")
    return price


def validate_timestamps(observed_at: datetime, collected_at: datetime) -> None:
    """Ensure both timestamps are timezone-aware."""
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware.")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware.")


def validate_bounded_metadata(
    payload: dict[str, Any],
    *,
    field_name: str = "metadata",
    max_bytes: int = 16_384,
    max_depth: int = 5,
) -> dict[str, Any]:
    """Validate JSON size, nesting depth, and reject credential-like keys."""
    serialized = json.dumps(payload, default=str)
    if len(serialized.encode("utf-8")) > max_bytes:
        raise ValueError(f"{field_name} exceeds maximum size of {max_bytes} bytes.")

    def _walk(obj: Any, depth: int) -> None:
        if depth > max_depth:
            raise ValueError(f"{field_name} exceeds maximum nesting depth of {max_depth}.")
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_low = str(k).lower()
                if any(part in key_low for part in _FORBIDDEN_KEY_PARTS):
                    raise ValueError(f"{field_name} contains forbidden credential-like key: {k!r}")
                _walk(v, depth + 1)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item, depth + 1)

    _walk(payload, 1)
    return payload
