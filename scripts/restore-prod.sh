#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

BACKUP_PATH="${1:-}"
CONFIRMATION="${2:-}"
if [[ -z "${BACKUP_PATH}" || "${CONFIRMATION}" != "--yes" ]]; then
  echo "Usage: scripts/restore-prod.sh <backup-directory> --yes" >&2
  exit 1
fi

load_prod_env
load_release
require_safe_prod_config

for filename in manifest.json SHA256SUMS postgres.dump qdrant.snapshot uploads.tar.gz; do
  if [[ ! -f "${BACKUP_PATH}/${filename}" ]]; then
    echo "[restore][fail] Missing ${BACKUP_PATH}/${filename}" >&2
    exit 1
  fi
done

(cd "${BACKUP_PATH}" && shasum -a 256 -c SHA256SUMS)

echo "[restore] Creating a safety backup of the current instance"
"${SCRIPT_DIR}/backup-prod.sh"

BACKUP_RELEASE="$(
  python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['release'])" \
    "${BACKUP_PATH}/manifest.json"
)"
if [[ -d "${PROD_HOME}/releases/${BACKUP_RELEASE}" ]]; then
  CONTEXTO_RELEASE="${BACKUP_RELEASE}"
  export CONTEXTO_RELEASE
fi

echo "[restore] Stopping application services"
for service in backend celery-worker celery-beat frontend; do
  launchctl bootout "gui/$(id -u)/com.contexto.${service}" >/dev/null 2>&1 || true
done

echo "[restore] PostgreSQL"
POSTGRES_CONTAINER="$(docker ps --filter volume=contexto_postgres_data --format '{{.ID}}' | awk 'NR == 1')"
docker exec "${POSTGRES_CONTAINER}" dropdb --force -U "${POSTGRES_USER}" "${POSTGRES_DB}"
docker exec "${POSTGRES_CONTAINER}" createdb -U "${POSTGRES_USER}" "${POSTGRES_DB}"
docker exec -i "${POSTGRES_CONTAINER}" pg_restore \
  -U "${POSTGRES_USER}" \
  -d "${POSTGRES_DB}" \
  --no-owner \
  --no-privileges \
  <"${BACKUP_PATH}/postgres.dump"

echo "[restore] Qdrant"
curl -fsS -X PUT \
  "http://127.0.0.1:6333/collections/${QDRANT_COLLECTION}/snapshots/upload?priority=snapshot" \
  -F "snapshot=@${BACKUP_PATH}/qdrant.snapshot" \
  >/dev/null

echo "[restore] uploads"
find "${LOCAL_STORAGE_DIR}" -mindepth 1 -delete
tar -xzf "${BACKUP_PATH}/uploads.tar.gz" -C "${LOCAL_STORAGE_DIR}"

printf '%s\n' "${CONTEXTO_RELEASE}" >"${PROD_RELEASE_FILE}"
ln -sfn "${PROD_HOME}/releases/${CONTEXTO_RELEASE}" "${PROD_HOME}/current"
"${SCRIPT_DIR}/install-prod-services.sh"

if [[ "${RAG_CONTEXT_GRAPH_ENABLED:-false}" == "true" ]]; then
  echo "[restore] Rebuilding derived Neo4j context graph (required; RAG_CONTEXT_GRAPH_ENABLED=true)"
  (
    cd "${PROD_HOME}/current/backend"
    .venv/bin/python scripts/rebuild_context_graph.py
  )
else
  echo "[restore] Graph flag is off; skipping Neo4j rebuild"
fi

"${SCRIPT_DIR}/verify-prod.sh"
echo "[restore][ok] Restored ${BACKUP_PATH}"
