"""Unit tests for Settings and ADR-013 fail-fast security validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from mip.config.settings import Settings


def test_localhost_default_allows_auth_none() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="http://localhost:8000",
    )
    assert settings.MIP_AUTH_MODE == "none"
    assert settings.MIP_ENABLE_DOCS is True


def test_lan_mode_rejects_auth_none() -> None:
    with pytest.raises(ValidationError, match="ADR-013"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="none",
            MIP_BIND_HOST="127.0.0.1",
            MIP_PUBLIC_URL="http://localhost:8000",
        )


def test_non_localhost_public_url_rejects_auth_none_even_on_loopback_bind() -> None:
    with pytest.raises(ValidationError, match="ADR-013"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="localhost",
            MIP_AUTH_MODE="none",
            MIP_BIND_HOST="127.0.0.1",
            MIP_PUBLIC_URL="https://mip.internal.lan",
        )


def test_token_mode_requires_token_and_production_length() -> None:
    with pytest.raises(ValidationError, match="MIP_API_AUTH_TOKEN"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="token",
            MIP_API_AUTH_TOKEN="",
        )

    with pytest.raises(ValidationError, match="32 characters"):
        Settings(
            _env_file=None,
            MIP_ENV="production",
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="token",
            MIP_API_AUTH_TOKEN="short-token",
        )

    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="a" * 32,
    )
    assert settings.MIP_ENABLE_DOCS is False


def test_direct_lan_bind_with_token_succeeds_and_none_fails() -> None:
    with pytest.raises(ValidationError, match="ADR-013"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="none",
            MIP_BIND_HOST="192.0.2.10",
            MIP_PUBLIC_URL="http://192.0.2.10:8000",
        )

    lan_settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_BIND_HOST="192.0.2.10",
        MIP_PUBLIC_URL="http://192.0.2.10:8000",
        MIP_API_AUTH_TOKEN="a" * 32,
    )
    assert lan_settings.MIP_BIND_HOST == "192.0.2.10"
    assert lan_settings.MIP_AUTH_MODE == "token"


def test_default_heartbeat_path_uses_system_tempdir(localhost_settings: Settings) -> None:
    import tempfile

    assert localhost_settings.MIP_WORKER_HEARTBEAT_PATH.startswith(tempfile.gettempdir())


def test_reverse_proxy_mode_requires_trusted_cidrs_and_rejects_wildcard() -> None:
    with pytest.raises(ValidationError, match="MIP_TRUSTED_PROXY_CIDRS"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_API_AUTH_TOKEN="a" * 32,
            MIP_TRUSTED_PROXY_CIDRS=[],
        )

    with pytest.raises(ValidationError, match="Wildcard CIDR"):
        Settings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_API_AUTH_TOKEN="a" * 32,
            MIP_TRUSTED_PROXY_CIDRS=["0.0.0.0/0"],
        )


def test_secret_file_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret_file = tmp_path / "api_token.txt"
    secret_file.write_text("s" * 40 + "\n", encoding="utf-8")
    monkeypatch.setenv("MIP_API_AUTH_TOKEN_FILE", str(secret_file))

    settings = Settings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
    )
    assert settings.MIP_API_AUTH_TOKEN is not None
    assert settings.MIP_API_AUTH_TOKEN.get_secret_value() == "s" * 40
