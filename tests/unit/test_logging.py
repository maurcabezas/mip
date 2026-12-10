"""Unit tests for structured logging secret redaction."""

from __future__ import annotations

from mip.observability.logging import _REDACTED, redact_sensitive_processor


def test_redacts_sensitive_keys_and_nested_dsn() -> None:
    event = {
        "event": "startup",
        "api_token": "super-secret-token",
        "Authorization": "Bearer secret-123",
        "nested": {
            "postgres_password": "db-password",
            "safe_field": "visible",
        },
        "db_url": "postgresql+asyncpg://mip:my-secret-pass@postgres:5432/mip",
    }

    sanitized = redact_sensitive_processor(None, "info", event)

    assert sanitized["api_token"] == _REDACTED
    assert sanitized["Authorization"] == _REDACTED
    assert sanitized["nested"]["postgres_password"] == _REDACTED
    assert sanitized["nested"]["safe_field"] == "visible"
    assert "my-secret-pass" not in sanitized["db_url"]
    assert _REDACTED in sanitized["db_url"]
