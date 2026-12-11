"""Unit tests for Dev/Test/Prod environment isolation, MIP_ENV_FILE, and scripts."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from mip.config.settings import Settings
from mip.dashboard.config import DashboardSettings
from tests.integration.conftest import validate_test_database_isolation

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_mip_env_file_prevents_inheriting_production_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prod_env = tmp_path / ".env"
    prod_env.write_text(
        "\n".join(
            [
                "MIP_ENV=production",
                "MIP_DEPLOYMENT_MODE=lan",
                "MIP_AUTH_MODE=token",
                "MIP_BIND_HOST=192.0.2.10",
                "MIP_PUBLIC_URL=http://192.0.2.10:8000",
                "MIP_API_AUTH_TOKEN=" + ("p" * 32),
                "DATABASE_URL=postgresql+asyncpg://prod:prodsecret@postgres:5432/mip",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    dev_env = tmp_path / ".env.dev"
    dev_env.write_text(
        "\n".join(
            [
                "MIP_ENV=development",
                "MIP_DEPLOYMENT_MODE=localhost",
                "MIP_AUTH_MODE=none",
                "MIP_BIND_HOST=127.0.0.1",
                "MIP_PUBLIC_URL=http://127.0.0.1:8005",
                "POSTGRES_HOST=127.0.0.1",
                "POSTGRES_PORT=5434",
                "POSTGRES_DB=mip_dev",
                "POSTGRES_USER=mip_dev",
                "POSTGRES_PASSWORD=mip-local-dev-only",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MIP_ENV_FILE", str(dev_env))

    backend_cfg = Settings()
    assert backend_cfg.MIP_ENV == "development"
    assert backend_cfg.MIP_DEPLOYMENT_MODE == "localhost"
    assert backend_cfg.MIP_AUTH_MODE == "none"
    assert backend_cfg.MIP_API_AUTH_TOKEN is None
    assert backend_cfg.async_database_url == (
        "postgresql+asyncpg://mip_dev:mip-local-dev-only@127.0.0.1:5434/mip_dev"
    )

    dash_cfg = DashboardSettings()
    assert dash_cfg.MIP_ENV == "development"
    assert dash_cfg.MIP_AUTH_MODE == "none"
    assert dash_cfg.MIP_API_AUTH_TOKEN is None

    # Without MIP_ENV_FILE, Settings still defaults to .env in CWD
    monkeypatch.delenv("MIP_ENV_FILE")
    prod_cfg = Settings()
    assert prod_cfg.MIP_DEPLOYMENT_MODE == "lan"
    assert "postgres:5432/mip" in prod_cfg.async_database_url

    # .env.dev.example parses cleanly through Settings & DashboardSettings (including JSON lists)
    monkeypatch.setenv("MIP_ENV_FILE", str(_REPO_ROOT / ".env.dev.example"))
    ex_cfg = Settings()
    assert ex_cfg.MIP_CORS_ORIGINS == [
        "http://127.0.0.1:8005",
        "http://localhost:8005",
        "http://127.0.0.1:8502",
        "http://localhost:8502",
    ]
    assert DashboardSettings().MIP_AUTH_MODE == "none"


def test_integration_db_isolation_guards(tmp_path: Path) -> None:
    prod_env = tmp_path / ".env"
    prod_env.write_text(
        "POSTGRES_USER=mip\nPOSTGRES_PASSWORD=super-prod-pass\n"
        "DATABASE_URL=postgresql+asyncpg://mip:super-prod-pass@127.0.0.1:5432/mip\n",
        encoding="utf-8",
    )

    # Valid isolated local test target
    validate_test_database_isolation(
        "postgresql://mip_test:mip-local-test-only@127.0.0.1:5435/mip_test",
        mode="admin",
        env={},
        prod_env_path=prod_env,
    )

    # Rejects production or dev Compose project names
    for proj in ("mip", "mip-dev"):
        with pytest.raises(RuntimeError, match="COMPOSE_PROJECT_NAME"):
            validate_test_database_isolation(
                "postgresql://mip_test:mip-local-test-only@127.0.0.1:5435/mip_test",
                mode="admin",
                env={"COMPOSE_PROJECT_NAME": proj},
                prod_env_path=prod_env,
            )

    # Rejects non-loopback host
    with pytest.raises(RuntimeError, match="non-loopback"):
        validate_test_database_isolation(
            "postgresql://mip_test:mip-local-test-only@postgres:5435/mip_test",
            mode="admin",
            env={},
            prod_env_path=prod_env,
        )

    # Rejects local prod/dev ports outside CI, permits 5432 in GitHub Actions CI
    for bad_port in (5432, 5434):
        with pytest.raises(RuntimeError, match="port"):
            validate_test_database_isolation(
                f"postgresql://mip_test:mip-local-test-only@127.0.0.1:{bad_port}/mip_test",
                mode="admin",
                env={},
                prod_env_path=prod_env,
            )
    validate_test_database_isolation(
        "postgresql://mip:mip-ci-password@127.0.0.1:5432/postgres",
        mode="admin",
        env={"GITHUB_ACTIONS": "true"},
        prod_env_path=prod_env,
    )

    # Rejects protected DB names and non-mip_test direct DBs
    for bad_db in ("mip", "mip_dev"):
        with pytest.raises(RuntimeError, match="protected database"):
            validate_test_database_isolation(
                f"postgresql://mip_test:mip-local-test-only@127.0.0.1:5435/{bad_db}",
                mode="admin",
                env={},
                prod_env_path=prod_env,
            )
    with pytest.raises(RuntimeError, match="mip_test"):
        validate_test_database_isolation(
            "postgresql://mip_test:mip-local-test-only@127.0.0.1:5435/postgres",
            mode="direct",
            env={},
            prod_env_path=prod_env,
        )

    # Rejects production .env credentials
    with pytest.raises(RuntimeError, match="credentials"):
        validate_test_database_isolation(
            "postgresql://mip:super-prod-pass@127.0.0.1:5435/mip_test",
            mode="admin",
            env={},
            prod_env_path=prod_env,
        )


def test_shell_scripts_syntax_permissions_and_safety() -> None:
    run_dev = _REPO_ROOT / "run_dev.sh"
    deploy = _REPO_ROOT / "deploy.sh"

    for script in (run_dev, deploy):
        assert script.is_file()
        assert os.access(script, os.X_OK), f"{script.name} must be executable"
        text = script.read_text(encoding="utf-8")
        assert text.startswith("#!/usr/bin/env bash\n")
        assert "set -Eeuo pipefail" in text
        assert "10.0.1." not in text
        assert "/mnt/storage_apps" not in text
        bash_bin = shutil.which("bash")
        assert bash_bin is not None
        subprocess.run([bash_bin, "-n", str(script)], check=True)  # noqa: S603

    run_dev_code = "\n".join(
        line
        for line in run_dev.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert "fuser -k" not in run_dev_code
    assert "source " not in run_dev_code
    assert "setsid" in run_dev_code
    assert ".env.dev" in run_dev_code

    deploy_code = "\n".join(
        line
        for line in deploy.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert "down -v" not in deploy_code
    assert "volume rm" not in deploy_code
    assert "pg_dump" in deploy_code
