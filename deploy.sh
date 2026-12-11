#!/usr/bin/env bash
set -Eeuo pipefail

# ---------------------------------------------------------------------------
# MIP Production Deployment Script (Manual Operator Execution Only)
# ---------------------------------------------------------------------------
# - Uses production .env and docker-compose.yml (project: mip).
# - NEVER runs `docker compose down -v` or deletes PostgreSQL volumes.
# - Requires explicit confirmation before running production Alembic migrations.
# - Stops immediately if migrations fail; never auto-deletes/rolls back data.
# ---------------------------------------------------------------------------

unset COMPOSE_PROJECT_NAME

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$REPO_ROOT"

log_info() { printf '[DEPLOY INFO] %s\n' "$*"; }
log_ok() { printf '[DEPLOY OK]   %s\n' "$*"; }
log_warn() { printf '[DEPLOY WARN] %s\n' "$*" >&2; }
log_err() { printf '[DEPLOY ERR]  %s\n' "$*" >&2; }

require_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        log_err "Required command '$1' is not installed or not in PATH."
        exit 1
    fi
}

require_cmd docker
require_cmd python3

if ! docker info >/dev/null 2>&1; then
    log_err "Docker daemon is not reachable."
    exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
    log_err "Docker Compose v2 ('docker compose') is required."
    exit 1
fi

PROD_ENV_FILE="${REPO_ROOT}/.env"
if [[ ! -f "$PROD_ENV_FILE" ]]; then
    log_err "Production .env file not found at ${PROD_ENV_FILE}."
    log_err "Copy .env.example to .env and configure production settings before deploying."
    exit 2
fi

# Read-only .env audit in Python: validates required keys and prints ONLY non-secret metadata.
ENV_SUMMARY="$(python3 - "$PROD_ENV_FILE" <<'PYEOF'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
cfg: dict[str, str] = {}
for raw_line in env_path.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    cfg[k.strip()] = v.strip().strip("'\"")

required = [
    "MIP_ENV",
    "MIP_DEPLOYMENT_MODE",
    "MIP_AUTH_MODE",
    "MIP_BIND_HOST",
    "MIP_PUBLIC_URL",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
]
missing = [k for k in required if not cfg.get(k)]
if missing:
    print(f"Missing required .env keys: {', '.join(missing)}", file=sys.stderr)
    sys.exit(2)

if cfg["MIP_ENV"] == "production" and cfg["POSTGRES_PASSWORD"] == "mip-dev-password":
    print("Refusing deployment: POSTGRES_PASSWORD is still set to default 'mip-dev-password'.", file=sys.stderr)
    sys.exit(2)

if cfg["MIP_DEPLOYMENT_MODE"] == "lan" and cfg["MIP_AUTH_MODE"] == "none":
    print("ADR-013 violation: MIP_AUTH_MODE=none is forbidden when MIP_DEPLOYMENT_MODE=lan.", file=sys.stderr)
    sys.exit(2)

if cfg["MIP_AUTH_MODE"] in ("token", "reverse_proxy") and not cfg.get("MIP_API_AUTH_TOKEN"):
    print(f"ADR-013 violation: MIP_API_AUTH_TOKEN is required for MIP_AUTH_MODE={cfg['MIP_AUTH_MODE']}.", file=sys.stderr)
    sys.exit(2)

if cfg["MIP_AUTH_MODE"] == "reverse_proxy" and not cfg.get("MIP_PROXY_SHARED_SECRET"):
    print("Trust-boundary violation: MIP_PROXY_SHARED_SECRET is required for reverse_proxy mode.", file=sys.stderr)
    sys.exit(2)

print(
    f"{cfg['MIP_ENV']}|{cfg['MIP_DEPLOYMENT_MODE']}|{cfg['MIP_AUTH_MODE']}|"
    f"{cfg['MIP_BIND_HOST']}|{cfg['MIP_PUBLIC_URL']}|{cfg['POSTGRES_DB']}|{cfg['POSTGRES_USER']}"
)
PYEOF
)"

IFS='|' read -r ENV_NAME DEPLOY_MODE AUTH_MODE BIND_HOST PUBLIC_URL PG_DB PG_USER <<<"$ENV_SUMMARY"

echo "==========================================================================="
echo " MIP Production Deployment Summary"
echo "==========================================================================="
echo "  Repository:      ${REPO_ROOT}"
echo "  Compose File:    docker-compose.yml (project: mip)"
echo "  Target Services: postgres, migrator, api, worker, dashboard"
echo "  Environment:     ${ENV_NAME} (${DEPLOY_MODE}, auth=${AUTH_MODE})"
echo "  Bind Host:       ${BIND_HOST} (public URL: ${PUBLIC_URL})"
echo "  Database:        ${PG_DB} (user: ${PG_USER}, persistent volume: mip_pg_data)"
echo "==========================================================================="

log_info "Validating production Compose configuration..."
docker compose -f docker-compose.yml config -q
log_ok "Compose configuration is valid."

log_info "Building production images (migrator, api, worker, dashboard)..."
docker compose -f docker-compose.yml build migrator api worker dashboard
log_ok "Production images built."

log_info "Ensuring PostgreSQL is running and healthy (preserving mip_pg_data volume)..."
docker compose -f docker-compose.yml up -d postgres

pg_healthy=0
for _ in $(seq 1 30); do
    if [[ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml ps -q postgres)" 2>/dev/null || true)" == "healthy" ]]; then
        pg_healthy=1
        break
    fi
    sleep 1
done

if [[ "$pg_healthy" -ne 1 ]]; then
    log_err "Production postgres container did not become healthy."
    exit 3
fi

PG_PORTS="$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$(docker compose -f docker-compose.yml ps -q postgres)")"
if [[ "$PG_PORTS" != *'"5432/tcp":null'* ]]; then
    log_err "Security check failed: PostgreSQL port 5432 appears published (${PG_PORTS})."
    exit 3
fi
log_ok "PostgreSQL is healthy and isolated (5432/tcp unpublished)."

echo ""
log_warn "Recommended pre-migration PostgreSQL backup command:"
echo "  mkdir -p backups && docker compose -f docker-compose.yml exec -T postgres \\"
echo "    pg_dump -Fc -U \"${PG_USER}\" \"${PG_DB}\" \\"
echo "    > \"backups/mip_pre_migrate_\$(date -u +%Y%m%dT%H%M%SZ).dump\""
echo ""

if [[ ! -t 0 ]]; then
    log_err "Interactive terminal required to confirm production Alembic migrations."
    exit 4
fi

read -r -p "Type 'yes' to run Alembic migrations against production database '${PG_DB}': " CONFIRM
if [[ "$CONFIRM" != "yes" ]]; then
    log_warn "Deployment aborted before migrations. No services or data were modified."
    exit 0
fi

# NOTE: Migrations run via one-shot `migrator`. If this fails, we stop immediately
# and NEVER delete volumes or automatically roll back persistent data.
log_info "Running production Alembic migrations via migrator..."
if ! docker compose -f docker-compose.yml run --rm migrator; then
    log_err "Production Alembic migration failed!"
    log_err "api, worker, dashboard, and persistent volume mip_pg_data were NOT modified."
    exit 5
fi
log_ok "Production migrations succeeded."

# Selective in-place update without `docker compose down` or volume removal.
log_info "Updating application services (api, worker, dashboard)..."
docker compose -f docker-compose.yml up -d api worker dashboard

log_info "Waiting for services to report healthy..."
all_healthy=0
for _ in $(seq 1 45); do
    api_h="$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml ps -q api)" 2>/dev/null || true)"
    wrk_h="$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml ps -q worker)" 2>/dev/null || true)"
    dsh_h="$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml ps -q dashboard)" 2>/dev/null || true)"
    if [[ "$api_h" == "healthy" && "$wrk_h" == "healthy" && "$dsh_h" == "healthy" ]]; then
        all_healthy=1
        break
    fi
    sleep 2
done

if [[ "$all_healthy" -ne 1 ]]; then
    log_err "One or more services failed to become healthy within 90s."
    docker compose -f docker-compose.yml ps >&2
    exit 6
fi

PROBE_HOST="$BIND_HOST"
if [[ "$PROBE_HOST" == "0.0.0.0" ]]; then
    PROBE_HOST="127.0.0.1"
fi

python3 - "$PROBE_HOST" <<'PYEOF'
import sys, urllib.request
host = sys.argv[1]
for url in (
    f"http://{host}:8000/health",
    f"http://{host}:8000/ready",
    f"http://{host}:8501/_stcore/health",
):
    with urllib.request.urlopen(url, timeout=5) as resp:
        if resp.status != 200:
            raise SystemExit(f"Probe failed for {url}: HTTP {resp.status}")
print("HTTP probes passed: /health, /ready, /_stcore/health")
PYEOF

echo ""
log_ok "MIP production deployment complete!"
docker compose -f docker-compose.yml ps
echo ""
echo "  API URL:       http://${PROBE_HOST}:8000"
echo "  Dashboard URL: http://${PROBE_HOST}:8501"
