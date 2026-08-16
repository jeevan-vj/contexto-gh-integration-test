#!/usr/bin/env bash

set -euo pipefail

SERVICE="${1:-}"
PROD_HOME="${CONTEXTO_PROD_HOME:-${HOME}/.contexto/prod}"
PROD_ENV_FILE="${CONTEXTO_PROD_ENV_FILE:-${PROD_HOME}/.env}"
CURRENT_DIR="${PROD_HOME}/current"

if [[ ! -f "${PROD_ENV_FILE}" || ! -d "${CURRENT_DIR}" ]]; then
  echo "[service][fail] Production environment or current release is missing" >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "${PROD_ENV_FILE}"
set +a

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

case "${SERVICE}" in
  backend)
    cd "${CURRENT_DIR}/backend"
    .venv/bin/python -c "from app.models.db import init_db; init_db()"
    .venv/bin/python -m alembic upgrade head
    exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    ;;
  celery-worker)
    cd "${CURRENT_DIR}/backend"
    exec .venv/bin/python -m celery -A app.celery_app worker -l info
    ;;
  celery-beat)
    cd "${CURRENT_DIR}/backend"
    exec .venv/bin/python -m celery -A app.celery_app beat -l info
    ;;
  frontend)
    cd "${CURRENT_DIR}/frontend"
    export HOSTNAME=127.0.0.1
    export PORT=3000
    exec node server.js
    ;;
  *)
    echo "Usage: run-prod-service.sh backend|celery-worker|celery-beat|frontend" >&2
    exit 1
    ;;
esac
