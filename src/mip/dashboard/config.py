"""Decoupled dashboard configuration and ADR-013 trust-boundary validation."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
_FORBIDDEN_IDENTITY_HEADERS = frozenset({"authorization", "x-mip-proxy-secret"})


def _read_secret_file(env_var: str) -> str | None:
    """Read a secret from `<ENV_VAR>_FILE` when configured (Docker secrets pattern)."""
    file_path = os.getenv(f"{env_var}_FILE")
    if not file_path:
        return None
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"{env_var}_FILE points to missing file: {file_path}")
    return path.read_text(encoding="utf-8").strip()


class DashboardSettings(BaseSettings):
    """Typed runtime settings for the HTTP-only Streamlit dashboard container."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    def __init__(self, **values: Any) -> None:
        if "_env_file" not in values and "MIP_ENV_FILE" in os.environ:
            override = os.environ["MIP_ENV_FILE"].strip()
            values["_env_file"] = override or None
        super().__init__(**values)

    MIP_ENV: Literal["development", "production"] = "development"
    MIP_DEPLOYMENT_MODE: Literal["localhost", "lan"] = "localhost"
    MIP_AUTH_MODE: Literal["none", "token", "reverse_proxy"] = "none"
    MIP_BIND_HOST: str = "127.0.0.1"
    MIP_PUBLIC_URL: str = "http://localhost:8000"

    MIP_API_BASE_URL: str = "http://127.0.0.1:8000"
    MIP_API_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.5, le=120.0)

    # Used ONLY for outbound service-to-service API auth in reverse_proxy mode.
    # Never auto-injected into user sessions in token mode.
    MIP_API_AUTH_TOKEN: SecretStr | None = None
    MIP_TRUSTED_IDENTITY_HEADER: str = "Remote-User"
    MIP_PROXY_SHARED_SECRET: SecretStr | None = None
    MIP_ALLOW_NON_LOOPBACK_PROXY_BIND: bool = False

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"

    @field_validator("MIP_API_AUTH_TOKEN", "MIP_PROXY_SHARED_SECRET", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("MIP_API_BASE_URL")
    @classmethod
    def _validate_api_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("MIP_API_BASE_URL must be a valid http(s) URL with a hostname.")
        return cleaned

    @field_validator("MIP_TRUSTED_IDENTITY_HEADER")
    @classmethod
    def _validate_identity_header(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or not _HEADER_NAME_RE.match(cleaned):
            raise ValueError("MIP_TRUSTED_IDENTITY_HEADER must be a valid HTTP header name.")
        if cleaned.lower() in _FORBIDDEN_IDENTITY_HEADERS:
            raise ValueError(f"MIP_TRUSTED_IDENTITY_HEADER cannot use reserved header '{cleaned}'.")
        return cleaned

    @model_validator(mode="after")
    def _validate_security_boundaries(self) -> DashboardSettings:
        for field_name in ("MIP_API_AUTH_TOKEN", "MIP_PROXY_SHARED_SECRET"):
            secret_val = _read_secret_file(field_name)
            if secret_val is not None:
                setattr(self, field_name, SecretStr(secret_val))

        parsed_public = urlparse(self.MIP_PUBLIC_URL)
        public_host = (parsed_public.hostname or "").lower()
        is_localhost_url = public_host in _LOCALHOST_HOSTS
        is_localhost_bind = self.MIP_BIND_HOST.lower() in _LOCALHOST_HOSTS

        if self.MIP_AUTH_MODE == "none" and (
            self.MIP_DEPLOYMENT_MODE != "localhost" or not is_localhost_bind or not is_localhost_url
        ):
            raise ValueError(
                "ADR-013 violation: MIP_AUTH_MODE='none' is permitted ONLY when "
                "MIP_DEPLOYMENT_MODE='localhost', MIP_BIND_HOST='127.0.0.1', and "
                "MIP_PUBLIC_URL resolves to localhost."
            )

        if self.MIP_AUTH_MODE == "reverse_proxy":
            api_token = (
                self.MIP_API_AUTH_TOKEN.get_secret_value() if self.MIP_API_AUTH_TOKEN else ""
            )
            if not api_token:
                raise ValueError(
                    "ADR-013 violation: MIP_API_AUTH_TOKEN is required when "
                    "MIP_AUTH_MODE='reverse_proxy'."
                )
            if self.MIP_ENV == "production" and len(api_token) < 32:
                raise ValueError(
                    "MIP_API_AUTH_TOKEN must be at least 32 characters in production mode."
                )

            proxy_secret = (
                self.MIP_PROXY_SHARED_SECRET.get_secret_value()
                if self.MIP_PROXY_SHARED_SECRET
                else ""
            )
            if not proxy_secret:
                raise ValueError(
                    "Trust-boundary violation: MIP_PROXY_SHARED_SECRET is required for "
                    "dashboard reverse_proxy mode so incoming identity headers are verified."
                )
            if self.MIP_ENV == "production" and len(proxy_secret) < 32:
                raise ValueError(
                    "MIP_PROXY_SHARED_SECRET must be at least 32 characters in production mode."
                )

            if not is_localhost_bind and not self.MIP_ALLOW_NON_LOOPBACK_PROXY_BIND:
                raise ValueError(
                    "Trust-boundary violation: MIP_BIND_HOST must be loopback in "
                    "reverse_proxy mode unless MIP_ALLOW_NON_LOOPBACK_PROXY_BIND=true."
                )

        return self


@lru_cache(maxsize=1)
def get_dashboard_settings() -> DashboardSettings:
    """Return cached DashboardSettings instance."""
    return DashboardSettings()
