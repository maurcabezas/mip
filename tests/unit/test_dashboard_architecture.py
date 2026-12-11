"""Unit tests enforcing HTTP-only dashboard boundaries and ADR-013 trust boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from mip.dashboard.auth import verify_reverse_proxy_headers
from mip.dashboard.config import DashboardSettings

_DASHBOARD_DIR = Path(__file__).resolve().parents[2] / "src" / "mip" / "dashboard"
_FORBIDDEN_PREFIXES = (
    "mip.storage",
    "mip.analytics.service",
    "mip.ingestion",
    "mip.worker",
    "sqlalchemy",
    "asyncpg",
    "alembic",
)


def test_dashboard_has_zero_direct_database_or_backend_service_imports() -> None:
    py_files = sorted(_DASHBOARD_DIR.glob("*.py"))
    assert py_files, "Expected dashboard Python modules to exist"

    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(_FORBIDDEN_PREFIXES), (
                        f"Forbidden import {alias.name!r} in {path.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(_FORBIDDEN_PREFIXES), (
                    f"Forbidden import from {node.module!r} in {path.name}"
                )


def test_dashboard_settings_adr013_localhost_and_token_rules() -> None:
    local = DashboardSettings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="http://localhost:8000",
        MIP_API_BASE_URL="http://api:8000",
    )
    assert local.MIP_API_BASE_URL == "http://api:8000"

    with pytest.raises(ValidationError, match="ADR-013"):
        DashboardSettings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="none",
        )

    with pytest.raises(ValidationError, match="MIP_API_BASE_URL"):
        DashboardSettings(_env_file=None, MIP_API_BASE_URL="ftp://api:8000")

    # Token mode does not require ambient MIP_API_AUTH_TOKEN on dashboard
    token_cfg = DashboardSettings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_BIND_HOST="192.0.2.10",
        MIP_PUBLIC_URL="http://192.0.2.10:8000",
    )
    assert token_cfg.MIP_AUTH_MODE == "token"


def test_dashboard_settings_reverse_proxy_trust_boundary_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValidationError, match="MIP_API_AUTH_TOKEN"):
        DashboardSettings(
            _env_file=None,
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
        )

    with pytest.raises(ValidationError, match="MIP_PROXY_SHARED_SECRET"):
        DashboardSettings(
            _env_file=None,
            MIP_ENV="production",
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_API_AUTH_TOKEN="a" * 32,
        )

    with pytest.raises(ValidationError, match="32 characters"):
        DashboardSettings(
            _env_file=None,
            MIP_ENV="production",
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_API_AUTH_TOKEN="a" * 32,
            MIP_PROXY_SHARED_SECRET="too-short",
        )

    with pytest.raises(ValidationError, match="loopback"):
        DashboardSettings(
            _env_file=None,
            MIP_ENV="production",
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_BIND_HOST="192.0.2.10",
            MIP_API_AUTH_TOKEN="a" * 32,
            MIP_PROXY_SHARED_SECRET="b" * 32,
        )

    with pytest.raises(ValidationError, match="reserved header"):
        DashboardSettings(
            _env_file=None,
            MIP_ENV="production",
            MIP_DEPLOYMENT_MODE="lan",
            MIP_AUTH_MODE="reverse_proxy",
            MIP_API_AUTH_TOKEN="a" * 32,
            MIP_PROXY_SHARED_SECRET="b" * 32,
            MIP_TRUSTED_IDENTITY_HEADER="Authorization",
        )

    tok_file = tmp_path / "tok.txt"
    sec_file = tmp_path / "sec.txt"
    tok_file.write_text("a" * 36 + "\n", encoding="utf-8")
    sec_file.write_text("b" * 36 + "\n", encoding="utf-8")
    monkeypatch.setenv("MIP_API_AUTH_TOKEN_FILE", str(tok_file))
    monkeypatch.setenv("MIP_PROXY_SHARED_SECRET_FILE", str(sec_file))

    valid_proxy = DashboardSettings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="https://192.0.2.10",
    )
    assert valid_proxy.MIP_API_AUTH_TOKEN is not None
    assert valid_proxy.MIP_PROXY_SHARED_SECRET is not None


def test_verify_reverse_proxy_headers_rejects_untrusted_identities() -> None:
    settings = DashboardSettings(
        _env_file=None,
        MIP_ENV="production",
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="reverse_proxy",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="https://192.0.2.10",
        MIP_API_AUTH_TOKEN="a" * 32,
        MIP_PROXY_SHARED_SECRET="b" * 32,
        MIP_TRUSTED_IDENTITY_HEADER="Remote-User",
    )

    with pytest.raises(PermissionError, match="X-MIP-Proxy-Secret"):
        verify_reverse_proxy_headers({"Remote-User": "admin"}, settings)

    with pytest.raises(PermissionError, match="X-MIP-Proxy-Secret"):
        verify_reverse_proxy_headers(
            {"Remote-User": "admin", "X-MIP-Proxy-Secret": "wrong-secret"},
            settings,
        )

    with pytest.raises(PermissionError, match="Remote-User"):
        verify_reverse_proxy_headers({"X-MIP-Proxy-Secret": "b" * 32}, settings)

    with pytest.raises(PermissionError, match="Remote-User"):
        verify_reverse_proxy_headers(
            {"X-MIP-Proxy-Secret": "b" * 32, "Remote-User": "alice, admin"},
            settings,
        )

    with pytest.raises(PermissionError, match="Remote-User"):
        verify_reverse_proxy_headers(
            {"X-MIP-Proxy-Secret": "b" * 32, "Remote-User": "alice\r\nadmin"},
            settings,
        )

    session = verify_reverse_proxy_headers(
        {"x-mip-proxy-secret": "b" * 32, "remote-user": " elena "},
        settings,
    )
    assert session.actor == "elena"
    assert session.auth_mode == "reverse_proxy"
    assert session.bearer_token == "a" * 32
