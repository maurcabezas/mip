"""Shared pytest configuration and offline unit-test fixtures."""

from __future__ import annotations

import pytest

from mip.config.settings import Settings


@pytest.fixture
def localhost_settings() -> Settings:
    """Return valid localhost-only Settings for unit tests."""
    return Settings(
        _env_file=None,
        MIP_ENV="development",
        MIP_DEPLOYMENT_MODE="localhost",
        MIP_AUTH_MODE="none",
        MIP_BIND_HOST="127.0.0.1",
        MIP_PUBLIC_URL="http://localhost:8000",
    )
