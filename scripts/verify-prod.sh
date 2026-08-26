#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

load_prod_env
load_release
require_safe_prod_config

wait_for_url() {
  local url="$1"
  local attempts="${2:-60}"
  local attempt
  for ((attempt = 1; attempt <= attempts; attempt++)); do
    if curl -fsS --max-time 5 "${url}" >/dev/null; then
      return 0
    fi
    sleep 2
  done
  echo "[verify][fail] Timed out waiting for ${url}" >&2
  return 1
}

postgres_counts() {
  local container
  container="$(docker ps --filter volume=contexto_postgres_data --format '{{.ID}}' | awk 'NR == 1')"
  docker exec "${container}" psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Atc \
    "SELECT (SELECT count(*) FROM tenants) || ':' || (SELECT count(*) FROM users);"
}

qdrant_count() {
  curl -fsS -X POST \
    "http://127.0.0.1:6333/collections/${QDRANT_COLLECTION}/points/count" \
    -H "Content-Type: application/json" \
    -d '{"exact":true}' \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['count'])"
}

neo4j_ready() {
  docker volume inspect contexto_neo4j_data >/dev/null
  local container
  container="$(docker ps --filter volume=contexto_neo4j_data --format '{{.ID}}' | awk 'NR == 1')"
  if [[ -z "${container}" ]]; then
    echo "absent"
    return 0
  fi
  if ! docker exec "${container}" wget --no-verbose --tries=1 --spider http://localhost:7474 >/dev/null 2>&1; then
    echo "[verify][fail] Neo4j health check failed" >&2
    return 1
  fi
  echo "healthy"
}

upload_count() {
  find "${LOCAL_STORAGE_DIR}" -type f | wc -l | tr -d '[:space:]'
}

echo "[verify] Infrastructure and service health"
compose_prod_infra ps
for service in backend celery-worker celery-beat frontend; do
  launchctl print "gui/$(id -u)/com.contexto.${service}" >/dev/null
done
wait_for_url "http://127.0.0.1:8000/health"
wait_for_url "http://127.0.0.1:3000"

if [[ "$(curl -fsS http://127.0.0.1:8000/health)" != '{"status":"ok"}' ]]; then
  echo "[verify][fail] Backend health payload is unexpected" >&2
  exit 1
fi

if [[ "${RAG_CONTEXT_GRAPH_ENABLED:-false}" == "true" ]]; then
  echo "[verify] Context graph readiness"
  wait_for_url "http://127.0.0.1:8000/health/ready"
  python3 - <<'PY'
import json
import urllib.request

payload = json.load(urllib.request.urlopen("http://127.0.0.1:8000/health/ready", timeout=10))
if payload.get("status") != "ok":
    raise SystemExit(f"[verify][fail] /health/ready status={payload.get('status')}")
PY
fi

HEADS="$(
  cd "${PROD_HOME}/current/backend"
  .venv/bin/python -m alembic heads
)"
CURRENT="$(
  cd "${PROD_HOME}/current/backend"
  .venv/bin/python -m alembic current
)"
HEAD_REV="$(awk '{print $1; exit}' <<<"${HEADS}")"
CURRENT_REV="$(awk '{print $1; exit}' <<<"${CURRENT}")"
if [[ -z "${HEAD_REV}" || "${CURRENT_REV}" != "${HEAD_REV}" ]]; then
  echo "[verify][fail] Alembic current (${CURRENT}) is not the installed head (${HEADS})" >&2
  exit 1
fi

curl -fsS --max-time 10 http://127.0.0.1:11434/api/tags \
  | python3 -c "import json,sys; assert json.load(sys.stdin).get('models')"

BEFORE_POSTGRES="$(postgres_counts)"
BEFORE_QDRANT="$(qdrant_count)"
BEFORE_UPLOADS="$(upload_count)"
BEFORE_NEO4J="$(neo4j_ready)"

echo "[verify] Restarting app services to prove persistent stores are independent"
for service in backend celery-worker celery-beat frontend; do
  launchctl kickstart -k "gui/$(id -u)/com.contexto.${service}"
done
wait_for_url "http://127.0.0.1:8000/health"
wait_for_url "http://127.0.0.1:3000"

AFTER_POSTGRES="$(postgres_counts)"
AFTER_QDRANT="$(qdrant_count)"
AFTER_UPLOADS="$(upload_count)"
AFTER_NEO4J="$(neo4j_ready)"

if [[ "${BEFORE_POSTGRES}" != "${AFTER_POSTGRES}" ]]; then
  echo "[verify][fail] PostgreSQL counts changed across restart" >&2
  exit 1
fi
if [[ "${BEFORE_QDRANT}" != "${AFTER_QDRANT}" ]]; then
  echo "[verify][fail] Qdrant count changed across restart" >&2
  exit 1
fi
if [[ "${BEFORE_UPLOADS}" != "${AFTER_UPLOADS}" ]]; then
  echo "[verify][fail] Upload count changed across restart" >&2
  exit 1
fi
if [[ "${BEFORE_NEO4J}" != "${AFTER_NEO4J}" ]]; then
  echo "[verify][fail] Neo4j health changed across restart" >&2
  exit 1
fi

echo "[verify][ok] release=${CONTEXTO_RELEASE}"
echo "[verify][ok] postgres tenants:users=${AFTER_POSTGRES}"
echo "[verify][ok] qdrant_points=${AFTER_QDRANT}"
echo "[verify][ok] uploaded_files=${AFTER_UPLOADS}"
echo "[verify][ok] neo4j=${AFTER_NEO4J}"
