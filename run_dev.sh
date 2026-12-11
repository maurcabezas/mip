#!/usr/bin/env bash
set -Eeuo pipefail

# ---------------------------------------------------------------------------
# MIP Development Launcher (Native Linux Python + Isolated Dev PostgreSQL)
# ---------------------------------------------------------------------------
# - Uses .env.dev (NEVER production .env) via MIP_ENV_FILE.
# - Starts ONLY the isolated mip-dev PostgreSQL container on 127.0.0.1:5434.
# - Runs FastAPI (--reload), Worker, and Streamlit natively via uv.
# - Tracks each service in its own process group (setsid) for clean Ctrl+C.
# ---------------------------------------------------------------------------

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$REPO_ROOT"

log_info() { printf '[DEV INFO] %s\n' "$*"; }
log_ok() { printf '[DEV OK]   %s\n' "$*"; }
log_warn() { printf '[DEV WARN] %s\n' "$*" >&2; }
log_err() { printf '[DEV ERR]  %s\n' "$*" >&2; }

require_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        log_err "Required command '$1' is not installed or not in PATH."
        exit 1
    fi
}

require_cmd uv
require_cmd python3
require_cmd docker
require_cmd setsid

if ! docker compose version >/dev/null 2>&1; then
    log_err "Docker Compose v2 ('docker compose') is required."
    exit 1
fi

DEV_ENV_FILE="${REPO_ROOT}/.env.dev"
if [[ ! -f "$DEV_ENV_FILE" ]]; then
    log_err "Missing ${DEV_ENV_FILE}."
    log_err "Create it from the template: cp .env.dev.example .env.dev"
    exit 2
fi

# Export MIP_ENV_FILE so all child processes (uvicorn reloader, alembic, worker, streamlit)
# read ONLY .env.dev via pydantic-settings without falling back to production .env.
# Read only scalar launcher settings in Python (never `source` .env.dev in Bash, which
# would strip JSON quotes from list fields like MIP_CORS_ORIGINS).
export MIP_ENV_FILE="$DEV_ENV_FILE"
DEV_META="$(python3 - "$DEV_ENV_FILE" <<'PYEOF'
import sys
from pathlib import Path

cfg: dict[str, str] = {}
for raw_line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    cfg[k.strip()] = v.strip().strip("'\"")

print(
    "|".join(
        [
            cfg.get("MIP_BIND_HOST", "127.0.0.1"),
            cfg.get("MIP_DEV_API_PORT", "8005"),
            cfg.get("MIP_DEV_DASHBOARD_PORT", "8502"),
            cfg.get("POSTGRES_HOST", "127.0.0.1"),
            cfg.get("POSTGRES_PORT", "5434"),
            cfg.get("POSTGRES_DB", "mip_dev"),
            cfg.get("POSTGRES_USER", "mip_dev"),
            cfg.get("MIP_WORKER_HEARTBEAT_PATH", "/tmp/mip_dev_worker_heartbeat"),
        ]
    )
)
PYEOF
)"

IFS='|' read -r MIP_BIND_HOST MIP_DEV_API_PORT MIP_DEV_DASHBOARD_PORT POSTGRES_HOST POSTGRES_PORT POSTGRES_DB POSTGRES_USER DEV_HEARTBEAT_PATH <<<"$DEV_META"

# Safety guards: refuse to target production database or ports.
if [[ "$POSTGRES_PORT" == "5432" ]] || [[ "$POSTGRES_DB" == "mip" ]]; then
    log_err "Safety guard: .env.dev must not target port 5432 or database 'mip'."
    exit 2
fi

if [[ "$POSTGRES_HOST" != "127.0.0.1" && "$POSTGRES_HOST" != "localhost" && "$POSTGRES_HOST" != "::1" ]]; then
    log_err "Safety guard: POSTGRES_HOST in .env.dev must be loopback, got '${POSTGRES_HOST}'."
    exit 2
fi

DEV_CLIENT_HOST="$MIP_BIND_HOST"
if [[ "$DEV_CLIENT_HOST" == "0.0.0.0" ]]; then
    DEV_CLIENT_HOST="127.0.0.1"
fi

# Check that dev ports are free without killing unrelated processes.
check_port_free() {
    local host="$1"
    local port="$2"
    local label="$3"
    if ! python3 - "$host" "$port" <<'PYEOF'
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
    sock.settimeout(0.5)
    if sock.connect_ex((host, port)) == 0:
        sys.exit(1)
PYEOF
    then
        log_err "Port ${host}:${port} (${label}) is already in use."
        log_err "Stop the conflicting process or change the port in .env.dev."
        exit 3
    fi
}

check_port_free "$DEV_CLIENT_HOST" "$MIP_DEV_API_PORT" "Dev FastAPI"
check_port_free "$DEV_CLIENT_HOST" "$MIP_DEV_DASHBOARD_PORT" "Dev Streamlit"

log_info "Synchronising locked uv environment (dev + dashboard extras)..."
uv sync --frozen --extra dev --extra dashboard

log_info "Starting isolated development PostgreSQL (project: mip-dev, port: ${POSTGRES_PORT})..."
docker compose -p mip-dev -f docker-compose.dev.yml --env-file "$DEV_ENV_FILE" up -d postgres

log_info "Waiting for mip-dev PostgreSQL to become healthy..."
pg_ready=0
for _ in $(seq 1 30); do
    if docker compose -p mip-dev -f docker-compose.dev.yml --env-file "$DEV_ENV_FILE" \
        exec -T postgres pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
        pg_ready=1
        break
    fi
    sleep 1
done

if [[ "$pg_ready" -ne 1 ]]; then
    log_err "mip-dev PostgreSQL did not become healthy within 30s."
    docker compose -p mip-dev -f docker-compose.dev.yml --env-file "$DEV_ENV_FILE" logs --tail=30 postgres >&2 || true
    exit 4
fi
log_ok "mip-dev PostgreSQL is healthy."

log_info "Applying Alembic migrations against development database '${POSTGRES_DB}'..."
uv run alembic upgrade head
log_ok "Development database migrations applied."

# Track each service by its own process group ID (PGID == PID from setsid).
declare -a DEV_PGIDS=()
declare -A DEV_NAMES=()
CLEANED_UP=0

cleanup() {
    local exit_code=$?
    if [[ "$CLEANED_UP" -eq 1 ]]; then
        return
    fi
    CLEANED_UP=1

    if [[ "${#DEV_PGIDS[@]}" -gt 0 ]]; then
        echo ""
        log_info "Stopping development process groups gracefully..."
        for pgid in "${DEV_PGIDS[@]}"; do
            if kill -0 -- "-${pgid}" 2>/dev/null; then
                kill -TERM -- "-${pgid}" 2>/dev/null || true
            fi
        done

        # Wait up to 10s for graceful shutdown before SIGKILL fallback.
        for _ in $(seq 1 40); do
            local alive=0
            for pgid in "${DEV_PGIDS[@]}"; do
                if kill -0 -- "-${pgid}" 2>/dev/null; then
                    alive=1
                    break
                fi
            done
            if [[ "$alive" -eq 0 ]]; then
                break
            fi
            sleep 0.25
        done

        for pgid in "${DEV_PGIDS[@]}"; do
            if kill -0 -- "-${pgid}" 2>/dev/null; then
                log_warn "Force-killing hung process group ${pgid} (${DEV_NAMES[$pgid]:-unknown})..."
                kill -KILL -- "-${pgid}" 2>/dev/null || true
            fi
        done
    fi

    rm -f "$DEV_HEARTBEAT_PATH"
    log_info "Native dev processes stopped. Dev PostgreSQL ('mip-dev') remains running."
    log_info "To stop dev PostgreSQL: docker compose -p mip-dev -f docker-compose.dev.yml --env-file .env.dev stop"
    exit "$exit_code"
}

trap cleanup INT TERM EXIT

log_info "Starting FastAPI dev server (--reload) on http://${DEV_CLIENT_HOST}:${MIP_DEV_API_PORT}..."
setsid uv run uvicorn mip.api.app:create_app --factory --reload --reload-dir src \
    --host "$MIP_BIND_HOST" --port "$MIP_DEV_API_PORT" &
API_PGID=$!
DEV_PGIDS+=("$API_PGID")
DEV_NAMES["$API_PGID"]="FastAPI"

log_info "Starting MIP worker process..."
MIP_WORKER_HEARTBEAT_PATH="$DEV_HEARTBEAT_PATH" setsid uv run python -m mip.worker.main &
WORKER_PGID=$!
DEV_PGIDS+=("$WORKER_PGID")
DEV_NAMES["$WORKER_PGID"]="Worker"

log_info "Starting Streamlit dashboard on http://${DEV_CLIENT_HOST}:${MIP_DEV_DASHBOARD_PORT}..."
MIP_API_BASE_URL="http://${DEV_CLIENT_HOST}:${MIP_DEV_API_PORT}" \
    setsid uv run streamlit run src/mip/dashboard/app.py \
    --server.headless=true \
    --server.address="$MIP_BIND_HOST" \
    --server.port="$MIP_DEV_DASHBOARD_PORT" \
    --server.enableXsrfProtection=true \
    --browser.gatherUsageStats=false \
    --client.toolbarMode=developer &
DASH_PGID=$!
DEV_PGIDS+=("$DASH_PGID")
DEV_NAMES["$DASH_PGID"]="Streamlit"

wait_http_ok() {
    local url="$1"
    local pgid="$2"
    local label="$3"
    for _ in $(seq 1 40); do
        if ! kill -0 -- "-${pgid}" 2>/dev/null; then
            log_err "${label} (PGID ${pgid}) exited prematurely during startup."
            return 1
        fi
        if python3 - "$url" <<'PYEOF'
import sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=1.5) as r:
        sys.exit(0 if r.status == 200 else 1)
except Exception:
    sys.exit(1)
PYEOF
        then
            return 0
        fi
        sleep 0.5
    done
    log_err "${label} did not pass health check at ${url} within 20s."
    return 1
}

wait_http_ok "http://${DEV_CLIENT_HOST}:${MIP_DEV_API_PORT}/health" "$API_PGID" "FastAPI"
wait_http_ok "http://${DEV_CLIENT_HOST}:${MIP_DEV_DASHBOARD_PORT}/_stcore/health" "$DASH_PGID" "Streamlit"

echo ""
log_ok "MIP development environment is running!"
echo "  FastAPI API:        http://${DEV_CLIENT_HOST}:${MIP_DEV_API_PORT}"
echo "  Swagger UI:         http://${DEV_CLIENT_HOST}:${MIP_DEV_API_PORT}/docs"
echo "  Streamlit UI:       http://${DEV_CLIENT_HOST}:${MIP_DEV_DASHBOARD_PORT}"
echo "  Dev PostgreSQL:     127.0.0.1:${POSTGRES_PORT}/${POSTGRES_DB} (container: mip-dev)"
echo "  Process Groups:     API=${API_PGID}  Worker=${WORKER_PGID}  Dashboard=${DASH_PGID}"
echo "  Press Ctrl+C to stop native dev processes cleanly."
echo ""

# Monitor child process groups; if any exits unexpectedly, trigger cleanup.
wait -n "${DEV_PGIDS[@]}"
log_warn "A development service exited; shutting down remaining dev processes."
