#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

TARGET_RELEASE="${1:-}"
if [[ -z "${TARGET_RELEASE}" ]]; then
  echo "Usage: scripts/rollback-prod.sh <existing-local-image-tag>" >&2
  exit 1
fi

load_prod_env
load_release
require_safe_prod_config

PREVIOUS_RELEASE="${CONTEXTO_RELEASE}"
if [[ ! -d "${PROD_HOME}/releases/${TARGET_RELEASE}/backend" \
  || ! -d "${PROD_HOME}/releases/${TARGET_RELEASE}/frontend" ]]; then
  echo "[rollback][fail] Unknown local release ${TARGET_RELEASE}" >&2
  exit 1
fi

"${SCRIPT_DIR}/backup-prod.sh"

CONTEXTO_RELEASE="${TARGET_RELEASE}"
export CONTEXTO_RELEASE
ln -sfn "${PROD_HOME}/releases/${TARGET_RELEASE}" "${PROD_HOME}/current"
for service in backend celery-worker celery-beat frontend; do
  launchctl kickstart -k "gui/$(id -u)/com.contexto.${service}"
done
if "${SCRIPT_DIR}/verify-prod.sh"; then
  printf '%s\n' "${TARGET_RELEASE}" >"${PROD_RELEASE_FILE}"
  echo "[rollback][ok] Switched from ${PREVIOUS_RELEASE} to ${TARGET_RELEASE}; data volumes were unchanged"
  exit 0
fi

echo "[rollback][fail] Target failed verification; restoring ${PREVIOUS_RELEASE}" >&2
CONTEXTO_RELEASE="${PREVIOUS_RELEASE}"
export CONTEXTO_RELEASE
ln -sfn "${PROD_HOME}/releases/${PREVIOUS_RELEASE}" "${PROD_HOME}/current"
for service in backend celery-worker celery-beat frontend; do
  launchctl kickstart -k "gui/$(id -u)/com.contexto.${service}"
done
exit 1
