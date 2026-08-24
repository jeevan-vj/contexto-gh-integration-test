#!/usr/bin/env bash

# Isolated development stack. Daily production stays on :3000 / :8000.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/dev-common.sh
source "${ROOT_DIR}/scripts/dev-common.sh"

echo "Starting isolated Contexto development environment..."
echo "  Daily instance remains at http://127.0.0.1:3000"
echo "  This checkout uses http://127.0.0.1:${DEV_UI_PORT} -> API :${DEV_API_PORT}"
echo "  Isolated Neo4j Bolt :${DEV_NEO4J_BOLT_PORT} (browser :${DEV_NEO4J_HTTP_PORT})"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "${ROOT_DIR}/.env"
  set +a
fi
if [[ -f "${ROOT_DIR}/backend/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "${ROOT_DIR}/backend/.env"
  set +a
fi
apply_dev_runtime_overrides

start_dev_infra

cd "${ROOT_DIR}/backend"
if [[ ! -d ".venv" ]]; then
  echo "Creating backend virtual environment..."
  python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  python -m pip install -e ".[dev]"
else
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

if [[ -f "alembic.ini" ]]; then
  echo "Creating schema and running migrations against isolated Postgres..."
  python -c "from app.models.db import init_db; init_db()"
  alembic upgrade head
fi

uvicorn app.main:app --reload --host 127.0.0.1 --port 8100 &
BACKEND_PID=$!

if ! (grep -qE "^USE_CELERY=false" ../.env 2>/dev/null || grep -qE "^USE_CELERY=false" .env 2>/dev/null); then
  echo "Starting Celery worker..."
  celery -A app.celery_app worker -l info &
  CELERY_WORKER_PID=$!
  echo "Starting Celery beat..."
  celery -A app.celery_app beat -l info &
  CELERY_BEAT_PID=$!
else
  CELERY_WORKER_PID=""
  CELERY_BEAT_PID=""
fi
cd "${ROOT_DIR}"

cd "${ROOT_DIR}/frontend"
if [[ ! -d "node_modules" ]]; then
  echo "Installing frontend dependencies..."
  npm install
fi
NEXT_PUBLIC_API_BASE_URL="http://127.0.0.1:8100" npm run dev -- --port 3100 &
FRONTEND_PID=$!
cd "${ROOT_DIR}"

echo ""
echo "Isolated development is running."
echo "  Frontend: http://127.0.0.1:3100"
echo "  Backend:  http://127.0.0.1:8100"
echo "  API Docs: http://127.0.0.1:8100/docs"
echo "  Daily prod: http://127.0.0.1:3000"
echo ""
echo "Publish this checkout to the daily instance with: ./scripts/deploy-prod.sh"
echo "Press Ctrl+C to stop the checkout processes (dev Docker volumes stay)."

cleanup() {
  echo ""
  echo "Stopping checkout processes..."
  kill "${BACKEND_PID}" 2>/dev/null || true
  kill "${FRONTEND_PID}" 2>/dev/null || true
  [[ -n "${CELERY_WORKER_PID}" ]] && kill "${CELERY_WORKER_PID}" 2>/dev/null || true
  [[ -n "${CELERY_BEAT_PID}" ]] && kill "${CELERY_BEAT_PID}" 2>/dev/null || true
  echo "Dev infrastructure left running. Stop it with: docker compose -f docker-compose.dev.yml down"
  exit 0
}

trap cleanup SIGINT SIGTERM
wait
