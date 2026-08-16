#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

load_prod_env
require_safe_prod_config

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DESTINATION="${1:-${PROD_BACKUP_DIR}/${TIMESTAMP}}"
mkdir -p "${DESTINATION}"
chmod 700 "${DESTINATION}"

POSTGRES_CONTAINER="$(docker ps --filter volume=contexto_postgres_data --format '{{.ID}}' | awk 'NR == 1')"
if [[ -z "${POSTGRES_CONTAINER}" ]]; then
  echo "[backup][fail] PostgreSQL must be running" >&2
  exit 1
fi

echo "[backup] PostgreSQL"
docker exec "${POSTGRES_CONTAINER}" \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc \
  >"${DESTINATION}/postgres.dump"

echo "[backup] Qdrant snapshot"
SNAPSHOT_RESPONSE="$(
  curl -fsS -X POST \
    "http://127.0.0.1:6333/collections/${QDRANT_COLLECTION}/snapshots"
)"
SNAPSHOT_NAME="$(
  printf '%s' "${SNAPSHOT_RESPONSE}" \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['name'])"
)"
curl -fsS \
  "http://127.0.0.1:6333/collections/${QDRANT_COLLECTION}/snapshots/${SNAPSHOT_NAME}" \
  -o "${DESTINATION}/qdrant.snapshot"

echo "[backup] uploads"
mkdir -p "${LOCAL_STORAGE_DIR}"
tar -czf "${DESTINATION}/uploads.tar.gz" -C "${LOCAL_STORAGE_DIR}" .

POSTGRES_ROWS="$(
  docker exec "${POSTGRES_CONTAINER}" \
    psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Atc \
    "SELECT json_build_object('tenants', (SELECT count(*) FROM tenants), 'users', (SELECT count(*) FROM users));"
)"
RELEASE="unreleased"
if [[ -f "${PROD_RELEASE_FILE}" ]]; then
  RELEASE="$(<"${PROD_RELEASE_FILE}")"
fi

python3 - "${DESTINATION}/manifest.json" "${TIMESTAMP}" "${RELEASE}" "${POSTGRES_ROWS}" <<'PY'
import json
import sys

path, created_at, release, postgres_rows = sys.argv[1:]
manifest = {
    "created_at": created_at,
    "release": release,
    "postgres": json.loads(postgres_rows),
    "qdrant": "qdrant.snapshot",
    "uploads": "uploads.tar.gz",
}
with open(path, "w", encoding="utf-8") as handle:
    json.dump(manifest, handle, indent=2)
    handle.write("\n")
PY

(cd "${DESTINATION}" && shasum -a 256 postgres.dump qdrant.snapshot uploads.tar.gz >SHA256SUMS)
echo "[backup][ok] ${DESTINATION}"
