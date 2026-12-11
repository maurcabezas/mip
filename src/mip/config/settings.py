"""Application configuration and ADR-013 fail-fast security validation."""

from __future__ import annotations

import ipaddress
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote_plus, urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _read_secret_file(env_var: str) -> str | None:
    """Read a secret from `<ENV_VAR>_FILE` if configured (Docker secrets pattern)."""
    file_path = os.getenv(f"{env_var}_FILE")
    if not file_path:
        return None
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"{env_var}_FILE points to missing file: {file_path}")
    return path.read_text(encoding="utf-8").strip()


class Settings(BaseSettings):
    """Typed runtime settings for MIP API, worker, and migrations."""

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

    # Runtime & Deployment
    MIP_ENV: Literal["development", "production"] = "development"
    MIP_DEPLOYMENT_MODE: Literal["localhost", "lan"] = "localhost"
    MIP_AUTH_MODE: Literal["none", "token", "reverse_proxy"] = "none"
    MIP_BIND_HOST: str = "127.0.0.1"
    MIP_PUBLIC_URL: str = "http://localhost:8000"
    MIP_CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:8000", "http://127.0.0.1:8000"]
    )
    MIP_ENABLE_DOCS: bool | None = None

    # Authentication & Reverse Proxy (ADR-013)
    MIP_API_AUTH_TOKEN: SecretStr | None = None
    MIP_TRUSTED_PROXY_CIDRS: list[str] = Field(default_factory=list)
    MIP_TRUSTED_IDENTITY_HEADER: str = "Remote-User"
    MIP_PROXY_SHARED_SECRET: SecretStr | None = None

    # Database
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = Field(default=5432, ge=1, le=65535)
    POSTGRES_DB: str = "mip"
    POSTGRES_USER: str = "mip"
    POSTGRES_PASSWORD: SecretStr = SecretStr("mip-dev-password")
    DATABASE_URL: SecretStr | None = None

    # Worker Heartbeat & Shutdown
    MIP_WORKER_HEARTBEAT_PATH: str = Field(
        default_factory=lambda: str(Path(tempfile.gettempdir()) / "mip_worker_heartbeat")
    )
    MIP_WORKER_HEARTBEAT_INTERVAL_SECONDS: int = Field(default=15, ge=1, le=300)
    MIP_WORKER_HEARTBEAT_MAX_AGE_SECONDS: int = Field(default=45, ge=5, le=600)
    MIP_WORKER_SHUTDOWN_TIMEOUT_SECONDS: int = Field(default=15, ge=1, le=120)

    # Observability
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"

    # Data Ingestion & Providers (Phase 2)
    MIP_HTTP_USER_AGENT: str = "MIP/0.1 (https://github.com/maurcabezas/mip)"
    MIP_ENABLE_PROVIDER_PLUGINS: bool = False
    MIP_CSV_MAX_UPLOAD_BYTES: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    MIP_RSS_MAX_RESPONSE_BYTES: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    MIP_ALLOW_HTTP_FEEDS: bool = False

    # Analytics & Semantic Clustering (Phase 3)
    MIP_ANALYTICS_CONFIG_VERSION: str = "v1.0"
    MIP_EMBEDDINGS_ENABLED: bool = False
    MIP_EMBEDDING_PROVIDER: Literal["none", "local"] = "none"
    MIP_EMBEDDING_MODEL: str = "intfloat/multilingual-e5-small"
    MIP_CLUSTERING_SIMILARITY_THRESHOLD: float = Field(default=0.78, ge=0.0, le=1.0)
    MIP_LEXICAL_SIMILARITY_THRESHOLD: float = Field(default=0.45, ge=0.0, le=1.0)

    # GenAI Intelligence Layer (Phase 5)
    MIP_LLM_PROVIDER: Literal["none", "ollama", "gemini", "openai"] = "none"
    MIP_ALLOW_CLOUD_LLM: bool = False
    MIP_OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    MIP_OLLAMA_MODEL: str = "llama3.2"
    MIP_GEMINI_API_KEY: SecretStr | None = None
    MIP_GEMINI_MODEL: str = "gemini-2.5-flash"
    MIP_OPENAI_API_KEY: SecretStr | None = None
    MIP_OPENAI_MODEL: str = "gpt-4o-mini"
    MIP_LLM_TIMEOUT_SECONDS: float = Field(default=30.0, ge=1.0, le=300.0)

    @field_validator(
        "MIP_API_AUTH_TOKEN",
        "MIP_PROXY_SHARED_SECRET",
        "MIP_GEMINI_API_KEY",
        "MIP_OPENAI_API_KEY",
        mode="before",
    )
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("MIP_TRUSTED_PROXY_CIDRS")
    @classmethod
    def _validate_proxy_cidrs(cls, cidrs: list[str]) -> list[str]:
        for cidr in cidrs:
            net = ipaddress.ip_network(cidr, strict=False)
            if net.prefixlen == 0:
                raise ValueError(f"Wildcard CIDR '{cidr}' is forbidden for MIP_TRUSTED_PROXY_CIDRS")
        return cidrs

    @model_validator(mode="after")
    def _apply_secret_files_and_security_guards(self) -> Settings:
        # Resolve *_FILE Docker secrets when present
        secret_fields = (
            "MIP_API_AUTH_TOKEN",
            "MIP_PROXY_SHARED_SECRET",
            "POSTGRES_PASSWORD",
            "DATABASE_URL",
            "MIP_GEMINI_API_KEY",
            "MIP_OPENAI_API_KEY",
        )
        for field_name in secret_fields:
            secret_val = _read_secret_file(field_name)
            if secret_val is not None:
                setattr(self, field_name, SecretStr(secret_val))

        # Default docs visibility: enabled only in localhost development unless explicitly set
        if self.MIP_ENABLE_DOCS is None:
            self.MIP_ENABLE_DOCS = (
                self.MIP_DEPLOYMENT_MODE == "localhost" and self.MIP_ENV == "development"
            )

        # ADR-013 Fail-Fast Authentication Guard
        parsed_url = urlparse(self.MIP_PUBLIC_URL)
        public_host = (parsed_url.hostname or "").lower()
        is_localhost_url = public_host in _LOCALHOST_HOSTS
        is_localhost_bind = self.MIP_BIND_HOST in _LOCALHOST_HOSTS

        if self.MIP_AUTH_MODE == "none" and (
            self.MIP_DEPLOYMENT_MODE != "localhost" or not is_localhost_bind or not is_localhost_url
        ):
            raise ValueError(
                "ADR-013 violation: MIP_AUTH_MODE='none' is permitted ONLY when "
                "MIP_DEPLOYMENT_MODE='localhost', MIP_BIND_HOST='127.0.0.1', and "
                "MIP_PUBLIC_URL resolves to localhost."
            )

        if self.MIP_AUTH_MODE in ("token", "reverse_proxy"):
            token = self.MIP_API_AUTH_TOKEN.get_secret_value() if self.MIP_API_AUTH_TOKEN else ""
            if not token:
                raise ValueError(
                    "ADR-013 violation: MIP_API_AUTH_TOKEN is required when "
                    f"MIP_AUTH_MODE='{self.MIP_AUTH_MODE}'."
                )
            if self.MIP_ENV == "production" and len(token) < 32:
                raise ValueError(
                    "MIP_API_AUTH_TOKEN must be at least 32 characters in production mode."
                )

        if self.MIP_LLM_PROVIDER in ("gemini", "openai") and not self.MIP_ALLOW_CLOUD_LLM:
            raise ValueError(
                f"Cloud LLM provider '{self.MIP_LLM_PROVIDER}' requires MIP_ALLOW_CLOUD_LLM=True."
            )
        if self.MIP_LLM_PROVIDER == "gemini" and not (
            self.MIP_GEMINI_API_KEY and self.MIP_GEMINI_API_KEY.get_secret_value()
        ):
            raise ValueError("MIP_GEMINI_API_KEY is required when MIP_LLM_PROVIDER='gemini'.")
        if self.MIP_LLM_PROVIDER == "openai" and not (
            self.MIP_OPENAI_API_KEY and self.MIP_OPENAI_API_KEY.get_secret_value()
        ):
            raise ValueError("MIP_OPENAI_API_KEY is required when MIP_LLM_PROVIDER='openai'.")

        if self.MIP_AUTH_MODE == "reverse_proxy" and not self.MIP_TRUSTED_PROXY_CIDRS:
            raise ValueError(
                "ADR-013 violation: MIP_TRUSTED_PROXY_CIDRS must be non-empty when "
                "MIP_AUTH_MODE='reverse_proxy'."
            )

        return self

    @property
    def async_database_url(self) -> str:
        """Return the asyncpg SQLAlchemy connection URL."""
        if self.DATABASE_URL is not None:
            return self.DATABASE_URL.get_secret_value()
        user = quote_plus(self.POSTGRES_USER)
        password = quote_plus(self.POSTGRES_PASSWORD.get_secret_value())
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
