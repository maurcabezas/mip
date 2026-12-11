"""Integration test fixtures with isolated per-run PostgreSQL database."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse, urlunparse

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from mip.config.settings import Settings, get_settings
from mip.storage.session import create_engine, create_session_factory

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FALLBACK_LOCK_ID = 871234
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_FORBIDDEN_COMPOSE_PROJECTS = frozenset({"mip", "mip-dev"})
_FORBIDDEN_DB_NAMES = frozenset({"mip", "mip_dev"})
_FORBIDDEN_LOCAL_PORTS = frozenset({5432, 5434})


def _parse_dotenv_readonly(env_path: Path) -> dict[str, str]:
    """Read key=value pairs from an env file without mutating os.environ or logging secrets."""
    if not env_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        parsed[key.strip()] = val.strip().strip("'\"")
    return parsed


def validate_test_database_isolation(
    dsn: str,
    *,
    mode: Literal["admin", "direct"],
    env: Mapping[str, str] | None = None,
    prod_env_path: Path | None = None,
) -> None:
    """Reject any integration-test database target that could touch production or dev DBs."""
    active_env = os.environ if env is None else env
    is_ci = active_env.get("GITHUB_ACTIONS", "").lower() == "true"

    compose_project = active_env.get("COMPOSE_PROJECT_NAME", "").strip().lower()
    if compose_project in _FORBIDDEN_COMPOSE_PROJECTS:
        raise RuntimeError(
            f"Refusing integration tests under COMPOSE_PROJECT_NAME={compose_project!r}."
        )

    normalized = dsn.replace("postgresql+asyncpg://", "postgresql://", 1)
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise RuntimeError(f"Refusing non-loopback integration test database host {host!r}.")

    port = parsed.port or 5432
    if not is_ci and port in _FORBIDDEN_LOCAL_PORTS:
        raise RuntimeError(
            f"Refusing integration test database port {port} (reserved for prod/dev)."
        )

    db_name = parsed.path.lstrip("/")
    if db_name in _FORBIDDEN_DB_NAMES:
        raise RuntimeError(f"Refusing integration tests against protected database {db_name!r}.")
    if mode == "direct" and not db_name.startswith("mip_test"):
        raise RuntimeError(
            f"Direct TEST_DATABASE_URL must target a 'mip_test*' database, got {db_name!r}."
        )

    if not is_ci:
        prod_values = _parse_dotenv_readonly(
            (_REPO_ROOT / ".env") if prod_env_path is None else prod_env_path
        )
        prod_dsn = prod_values.get("DATABASE_URL", "")
        if prod_dsn and normalized == prod_dsn.replace("postgresql+asyncpg://", "postgresql://", 1):
            raise RuntimeError("Refusing integration tests matching production .env DATABASE_URL.")

        prod_user = prod_values.get("POSTGRES_USER", "")
        prod_pass = prod_values.get("POSTGRES_PASSWORD", "")
        if (
            prod_user
            and prod_pass
            and (parsed.username or "") == prod_user
            and (parsed.password or "") == prod_pass
        ):
            raise RuntimeError(
                "Refusing integration tests using production .env database credentials."
            )


def build_alembic_config(db_url: str) -> Config:
    """Build an Alembic Config bound explicitly to db_url."""
    cfg = Config(str(_REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _swap_db_name(dsn: str, new_db: str) -> str:
    parsed = urlparse(dsn.replace("postgresql+asyncpg://", "postgresql://"))
    return urlunparse(parsed._replace(path=f"/{new_db}"))


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def integration_db_url() -> AsyncIterator[str]:
    """Provision an isolated ephemeral database per test run when admin URL is provided."""
    admin_url = os.getenv("TEST_DATABASE_ADMIN_URL")
    direct_url = os.getenv("TEST_DATABASE_URL")
    prev_database_url = os.environ.get("DATABASE_URL")
    get_settings.cache_clear()

    if admin_url:
        validate_test_database_isolation(admin_url, mode="admin")
        ephemeral_db = f"mip_test_{uuid.uuid4().hex[:12]}"
        conn = await asyncpg.connect(admin_url.replace("postgresql+asyncpg://", "postgresql://"))
        try:
            await conn.execute(f'CREATE DATABASE "{ephemeral_db}"')
        finally:
            await conn.close()

        test_dsn = _swap_db_name(admin_url, ephemeral_db)
        if not test_dsn.startswith("postgresql+asyncpg://"):
            test_dsn = test_dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
        os.environ["DATABASE_URL"] = test_dsn
        get_settings.cache_clear()
        try:
            yield test_dsn
        finally:
            if prev_database_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_database_url
            get_settings.cache_clear()

            conn = await asyncpg.connect(
                admin_url.replace("postgresql+asyncpg://", "postgresql://")
            )
            try:
                await conn.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = $1 AND pid <> pg_backend_pid()",
                    ephemeral_db,
                )
                await conn.execute(f'DROP DATABASE IF EXISTS "{ephemeral_db}"')
            finally:
                await conn.close()
    elif direct_url:
        validate_test_database_isolation(direct_url, mode="direct")
        os.environ["DATABASE_URL"] = direct_url
        get_settings.cache_clear()
        try:
            yield direct_url
        finally:
            if prev_database_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_database_url
            get_settings.cache_clear()
    else:
        pytest.skip("Set TEST_DATABASE_ADMIN_URL or TEST_DATABASE_URL to run integration tests.")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def migrated_db_url(integration_db_url: str) -> str:
    """Run Alembic upgrade head in a worker thread outside the active event loop."""
    cfg = build_alembic_config(integration_db_url)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    return integration_db_url


@pytest_asyncio.fixture
async def db_engine(migrated_db_url: str) -> AsyncIterator[AsyncEngine]:
    """Yield an async engine and clean tables serially before each test."""
    settings = Settings(_env_file=None, DATABASE_URL=migrated_db_url)
    engine = create_engine(settings)
    lock_conn = await engine.connect()
    await lock_conn.execute(
        text("SELECT pg_advisory_lock(:lock_id)"),
        {"lock_id": _FALLBACK_LOCK_ID},
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE "
                    "data_quality_records, content_evidence, normalized_observations, "
                    "raw_observations, keywords, geographic_markets, collection_jobs, "
                    "provider_configs, providers, audit_events, background_jobs "
                    "RESTART IDENTITY CASCADE"
                )
            )
        yield engine
    finally:
        await lock_conn.execute(
            text("SELECT pg_advisory_unlock(:lock_id)"),
            {"lock_id": _FALLBACK_LOCK_ID},
        )
        await lock_conn.close()
        await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return an async session factory bound to the clean test database."""
    return create_session_factory(db_engine)
