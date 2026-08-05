#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"

HOST="127.0.0.1"
PORT="8000"
WITH_INFRA="false"
INSTALL_DEPS="false"
AUTH_DISABLED_VALUE=""
PRINT_ONLY="false"

usage() {
  cat <<'EOF'
Usage: bash backend/scripts/start_backend_local.sh [options]

Options:
  --with-infra         Start docker-compose.dev.yml services first (postgres, qdrant, redis)
  --install            Create backend/.venv (if missing) and install backend deps
  --auth-disabled      Run backend with AUTH_DISABLED=true
  --host <host>        Uvicorn host (default: 127.0.0.1)
  --port <port>        Uvicorn port (default: 8000)
  --print-only         Print resolved runtime config and exit
  -h, --help           Show this help

Examples:
  bash backend/scripts/start_backend_local.sh --with-infra --install
  bash backend/scripts/start_backend_local.sh --auth-disabled
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-infra)
      WITH_INFRA="true"
      shift
      ;;
    --install)
      INSTALL_DEPS="true"
      shift
      ;;
    --auth-disabled)
      AUTH_DISABLED_VALUE="true"
      shift
      ;;
    --host)
      HOST="${2:-}"
      shift 2
      ;;
    --port)
      PORT="${2:-}"
      shift 2
      ;;
    --print-only)
      PRINT_ONLY="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$ROOT_DIR/.env"
  set +a
fi

if [[ -f "$BACKEND_DIR/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$BACKEND_DIR/.env"
  set +a
fi

export APP_ENV="${APP_ENV:-local}"
export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://contexto:contexto@localhost:5432/contexto}"
export QDRANT_URL="${QDRANT_URL:-http://localhost:6333}"
export JWT_SECRET_KEY="${JWT_SECRET_KEY:-dev_secret_key_change_me}"
export CONNECTOR_ENCRYPTION_KEY="${CONNECTOR_ENCRYPTION_KEY:-aWiimNxnpjoO9DlYNcU0Xz0zWwqEoHzGhzmoKvjU3kg=}"
export OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://localhost:11434}"

if [[ -n "$AUTH_DISABLED_VALUE" ]]; then
  export AUTH_DISABLED="$AUTH_DISABLED_VALUE"
fi

if [[ "$PRINT_ONLY" == "true" ]]; then
  cat <<EOF
Resolved backend runtime:
  APP_ENV=$APP_ENV
  AUTH_DISABLED=${AUTH_DISABLED:-false}
  DATABASE_URL=$DATABASE_URL
  QDRANT_URL=$QDRANT_URL
  OLLAMA_BASE_URL=$OLLAMA_BASE_URL
  HOST=$HOST
  PORT=$PORT
EOF
  exit 0
fi

if [[ "$WITH_INFRA" == "true" ]]; then
  echo "Starting infrastructure from docker-compose.dev.yml ..."
  docker-compose -f "$ROOT_DIR/docker-compose.dev.yml" up -d postgres qdrant redis

  echo "Waiting for Qdrant ..."
  until curl -fsS "http://localhost:6333/healthz" >/dev/null 2>&1; do
    sleep 1
  done

  echo "Waiting for Postgres ..."
  until docker-compose -f "$ROOT_DIR/docker-compose.dev.yml" exec -T postgres pg_isready -U contexto >/dev/null 2>&1; do
    sleep 1
  done
fi

cd "$BACKEND_DIR"

if [[ "$INSTALL_DEPS" == "true" && ! -d ".venv" ]]; then
  echo "Creating backend virtual environment ..."
  python3 -m venv .venv
fi

if [[ ! -d ".venv" ]]; then
  echo "backend/.venv not found. Run with --install or create it manually." >&2
  exit 1
fi

# shellcheck disable=SC1091
source ".venv/bin/activate"

if [[ "$INSTALL_DEPS" == "true" ]]; then
  echo "Installing backend dependencies ..."
  python -m pip install -e ".[dev]"
fi

echo "Starting backend on http://$HOST:$PORT ..."
exec uvicorn app.main:app --reload --host "$HOST" --port "$PORT"
