#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

mkdir -p "${PROD_HOME}" "${PROD_BACKUP_DIR}"
chmod 700 "${PROD_HOME}" "${PROD_BACKUP_DIR}"

if [[ ! -f "${PROD_ENV_FILE}" ]]; then
  JWT_SECRET="$(openssl rand -hex 48)"
  POSTGRES_PASSWORD="$(openssl rand -hex 32)"
  NEO4J_PASSWORD="$(openssl rand -hex 16)"
  FERNET_KEY="$(
    "${ROOT_DIR}/backend/.venv/bin/python" -c \
      "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  )"

  umask 077
  cat >"${PROD_ENV_FILE}" <<EOF
APP_ENV=production
AUTH_DISABLED=false
JWT_SECRET_KEY=${JWT_SECRET}
JWT_ALGORITHM=HS256
JWT_EXPIRES_MINUTES=480
CONNECTOR_ENCRYPTION_KEY=${FERNET_KEY}
MCP_REQUIRE_API_KEY=true

POSTGRES_USER=contexto
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
POSTGRES_DB=contexto
DATABASE_URL=postgresql+psycopg://contexto:${POSTGRES_PASSWORD}@127.0.0.1:5432/contexto
QDRANT_URL=http://127.0.0.1:6333
QDRANT_COLLECTION=knowledge_chunks
CELERY_BROKER_URL=redis://127.0.0.1:6379/0
REDIS_URL=redis://127.0.0.1:6379/0
USE_CELERY=true

STORAGE_TYPE=local
LOCAL_STORAGE_DIR=${PROD_HOME}/uploads
BACKEND_CORS_ORIGINS_STR=http://127.0.0.1:3000,http://localhost:3000
FRONTEND_BASE_URL=http://127.0.0.1:3000
CONNECTOR_OAUTH_REDIRECT_URI=http://127.0.0.1:8000/api/connectors/oauth/callback

LLM_PROVIDER=ollama
EMBEDDING_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_CHAT_MODEL=llama3
OLLAMA_EMBEDDING_MODEL=nomic-embed-text
RAG_PROFILE=default
RAG_KG_ENABLED=false
RAG_CONTEXT_GRAPH_ENABLED=false
NEO4J_URI=bolt://127.0.0.1:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=${NEO4J_PASSWORD}
NEO4J_AUTH=neo4j/${NEO4J_PASSWORD}
NEO4J_DATABASE=neo4j
KG_TEST_ENDPOINT_ENABLED=false
M365_TEAMS_NOTIFICATIONS_ENABLED=false
LOG_LEVEL=INFO
LOG_FORMAT=json
EOF
  chmod 600 "${PROD_ENV_FILE}"
  unset JWT_SECRET POSTGRES_PASSWORD FERNET_KEY NEO4J_PASSWORD
  echo "[deploy] Created private production environment at ${PROD_ENV_FILE}"
fi

if [[ ! -f "${PROD_HOME}/.adopted" ]]; then
  python3 - "${PROD_ENV_FILE}" "${PROD_HOME}" <<'PY'
import sys

path, prod_home = sys.argv[1:]
replacements = {
    "DATABASE_URL": None,
    "QDRANT_URL": "http://127.0.0.1:6333",
    "CELERY_BROKER_URL": "redis://127.0.0.1:6379/0",
    "REDIS_URL": "redis://127.0.0.1:6379/0",
    "LOCAL_STORAGE_DIR": f"{prod_home}/uploads",
    "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
}
lines = open(path, encoding="utf-8").read().splitlines()
values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
replacements["DATABASE_URL"] = (
    "postgresql+psycopg://"
    f"{values['POSTGRES_USER']}:{values['POSTGRES_PASSWORD']}@127.0.0.1:5432/{values['POSTGRES_DB']}"
)
updated = []
for line in lines:
    key = line.split("=", 1)[0] if "=" in line else ""
    updated.append(f"{key}={replacements[key]}" if key in replacements else line)
open(path, "w", encoding="utf-8").write("\n".join(updated) + "\n")
PY
fi

ensure_prod_neo4j_env
load_prod_env
require_safe_prod_config

RELEASE="${1:-local-$(git -C "${ROOT_DIR}" rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M%S)}"
export CONTEXTO_RELEASE="${RELEASE}"

docker volume inspect contexto_postgres_data >/dev/null
docker volume inspect contexto_qdrant_data >/dev/null
docker volume inspect contexto_redis_data >/dev/null
if ! docker volume inspect contexto_neo4j_data >/dev/null 2>&1; then
  docker volume create contexto_neo4j_data >/dev/null
fi

"${SCRIPT_DIR}/build-prod.sh" "${RELEASE}"

mkdir -p "${PROD_HOME}/uploads"
if [[ ! -f "${PROD_HOME}/.adopted" && -d "${ROOT_DIR}/backend/uploads" ]]; then
  rsync -a "${ROOT_DIR}/backend/uploads/" "${PROD_HOME}/uploads/"
fi

"${SCRIPT_DIR}/backup-prod.sh"

if [[ ! -f "${PROD_HOME}/.adopted" ]]; then
  POSTGRES_CONTAINER="$(docker ps --filter volume=contexto_postgres_data --format '{{.ID}}' | awk 'NR == 1')"
  if [[ -z "${POSTGRES_CONTAINER}" ]]; then
    echo "[deploy][fail] Existing PostgreSQL container must be running for first adoption" >&2
    exit 1
  fi

  OLD_CONNECTOR_KEY="$(
    awk -F= '/^CONNECTOR_ENCRYPTION_KEY=/{sub(/^[^=]*=/, ""); print; exit}' \
      "${ROOT_DIR}/backend/.env" 2>/dev/null || true
  )"
  if [[ -z "${OLD_CONNECTOR_KEY}" ]]; then
    OLD_CONNECTOR_KEY="$(
      awk -F= '/^CONNECTOR_ENCRYPTION_KEY=/{sub(/^[^=]*=/, ""); print; exit}' \
        "${ROOT_DIR}/.env" 2>/dev/null || true
    )"
  fi
  if [[ -z "${OLD_CONNECTOR_KEY}" ]]; then
    echo "[deploy][fail] Existing connectors require their current CONNECTOR_ENCRYPTION_KEY" >&2
    exit 1
  fi

  echo "[deploy] Rotating persisted connector credentials to the private production key"
  DATABASE_URL="postgresql+psycopg://contexto:contexto@127.0.0.1:5432/contexto" \
  OLD_CONNECTOR_ENCRYPTION_KEY="${OLD_CONNECTOR_KEY}" \
  NEW_CONNECTOR_ENCRYPTION_KEY="${CONNECTOR_ENCRYPTION_KEY}" \
    "${ROOT_DIR}/backend/.venv/bin/python" \
    "${ROOT_DIR}/backend/scripts/rotate_connector_encryption_key.py"
  unset OLD_CONNECTOR_KEY

  echo "[deploy] Rotating the PostgreSQL role password"
  docker exec "${POSTGRES_CONTAINER}" \
    psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
    -c "ALTER USER ${POSTGRES_USER} WITH PASSWORD '${POSTGRES_PASSWORD}';" \
    >/dev/null

fi

echo "[deploy] Pinning cached infrastructure images"
docker image tag postgres:16-alpine contexto-local/postgres:16.11
docker image tag qdrant/qdrant:latest contexto-local/qdrant:1.17.0
docker image tag redis:7-alpine contexto-local/redis:7
pin_neo4j_image

echo "[deploy] Starting production infrastructure"
compose_prod_infra up -d --wait --wait-timeout 180

echo "[deploy] Switching the immutable release"
ln -sfn "${PROD_HOME}/releases/${RELEASE}" "${PROD_HOME}/current"
printf '%s\n' "${RELEASE}" >"${PROD_RELEASE_FILE}"

for port in 8000 3000; do
  PIDS="$(lsof -tiTCP:"${port}" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "${PIDS}" ]]; then
    kill ${PIDS} >/dev/null 2>&1 || true
  fi
done

"${SCRIPT_DIR}/install-prod-services.sh"
touch "${PROD_HOME}/.adopted"
"${SCRIPT_DIR}/verify-prod.sh"
echo "[deploy][ok] Contexto ${RELEASE} is available at http://127.0.0.1:3000"
