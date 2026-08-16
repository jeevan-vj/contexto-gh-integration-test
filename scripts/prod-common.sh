#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROD_HOME="${CONTEXTO_PROD_HOME:-${HOME}/.contexto/prod}"
PROD_ENV_FILE="${CONTEXTO_PROD_ENV_FILE:-${PROD_HOME}/.env}"
PROD_RELEASE_FILE="${PROD_HOME}/release"
PROD_BACKUP_DIR="${CONTEXTO_PROD_BACKUP_DIR:-${HOME}/ContextoBackups}"
PROD_COMPOSE_FILE="${ROOT_DIR}/docker-compose.prod.yml"
PROD_INFRA_COMPOSE_FILE="${ROOT_DIR}/docker-compose.infra-prod.yml"

load_prod_env() {
  if [[ ! -f "${PROD_ENV_FILE}" ]]; then
    echo "[prod][fail] Missing ${PROD_ENV_FILE}. Run scripts/deploy-prod.sh first." >&2
    exit 1
  fi

  set -a
  # shellcheck source=/dev/null
  source "${PROD_ENV_FILE}"
  set +a

  export CONTEXTO_PROD_ENV_FILE="${PROD_ENV_FILE}"
}

load_release() {
  if [[ -n "${CONTEXTO_RELEASE:-}" ]]; then
    export CONTEXTO_RELEASE
    return
  fi
  if [[ ! -f "${PROD_RELEASE_FILE}" ]]; then
    echo "[prod][fail] Missing ${PROD_RELEASE_FILE}. Run scripts/deploy-prod.sh first." >&2
    exit 1
  fi
  CONTEXTO_RELEASE="$(<"${PROD_RELEASE_FILE}")"
  export CONTEXTO_RELEASE
}

compose_prod() {
  docker compose \
    --env-file "${PROD_ENV_FILE}" \
    -f "${PROD_COMPOSE_FILE}" \
    "$@"
}

compose_prod_infra() {
  docker compose \
    --env-file "${PROD_ENV_FILE}" \
    -f "${PROD_INFRA_COMPOSE_FILE}" \
    "$@"
}

require_safe_prod_config() {
  local required=(
    APP_ENV
    AUTH_DISABLED
    JWT_SECRET_KEY
    CONNECTOR_ENCRYPTION_KEY
    POSTGRES_USER
    POSTGRES_PASSWORD
    POSTGRES_DB
  )
  local name
  for name in "${required[@]}"; do
    if [[ -z "${!name:-}" ]]; then
      echo "[prod][fail] ${name} is required in ${PROD_ENV_FILE}" >&2
      exit 1
    fi
  done

  if [[ "${APP_ENV}" != "production" ]]; then
    echo "[prod][fail] APP_ENV must be production" >&2
    exit 1
  fi
  if [[ "${AUTH_DISABLED}" != "false" && "${AUTH_DISABLED}" != "False" && "${AUTH_DISABLED}" != "FALSE" ]]; then
    echo "[prod][fail] AUTH_DISABLED must be false" >&2
    exit 1
  fi
  if [[ "${JWT_SECRET_KEY}" == "change_me" || ${#JWT_SECRET_KEY} -lt 32 ]]; then
    echo "[prod][fail] JWT_SECRET_KEY must be a non-default 32+ character secret" >&2
    exit 1
  fi
  if [[ "${CONNECTOR_ENCRYPTION_KEY}" == "aWiimNxnpjoO9DlYNcU0Xz0zWwqEoHzGhzmoKvjU3kg=" ]]; then
    echo "[prod][fail] CONNECTOR_ENCRYPTION_KEY must not use the known development key" >&2
    exit 1
  fi
}
