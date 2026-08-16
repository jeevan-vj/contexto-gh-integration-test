#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

RELEASE="${1:-${CONTEXTO_RELEASE:-local-$(git -C "${ROOT_DIR}" rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M%S)}}"
RELEASE_DIR="${PROD_HOME}/releases/${RELEASE}"
API_URL="${NEXT_PUBLIC_API_BASE_URL:-http://127.0.0.1:8000}"

if [[ ! "${RELEASE}" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "[build][fail] Release may contain only letters, numbers, dot, underscore, and dash" >&2
  exit 1
fi

if [[ -e "${RELEASE_DIR}" ]]; then
  echo "[build][fail] Release already exists: ${RELEASE_DIR}" >&2
  exit 1
fi
if [[ ! -x "${ROOT_DIR}/backend/.venv/bin/python" ]]; then
  echo "[build][fail] backend/.venv is required for an offline local release" >&2
  exit 1
fi
if [[ ! -d "${ROOT_DIR}/frontend/node_modules" ]]; then
  echo "[build][fail] frontend/node_modules is required for an offline local release" >&2
  exit 1
fi

mkdir -p "${RELEASE_DIR}/backend" "${RELEASE_DIR}/frontend"

echo "[build] Backend release"
rsync -a \
  --exclude ".venv" \
  --exclude "uploads" \
  --exclude "__pycache__" \
  "${ROOT_DIR}/backend/" "${RELEASE_DIR}/backend/"

echo "[build] Cloning the Python runtime"
if ! cp -cR "${ROOT_DIR}/backend/.venv" "${RELEASE_DIR}/backend/.venv" 2>/dev/null; then
  cp -R "${ROOT_DIR}/backend/.venv" "${RELEASE_DIR}/backend/.venv"
fi

echo "[build] Frontend production bundle"
NEXT_PUBLIC_API_BASE_URL="${API_URL}" npm --prefix "${ROOT_DIR}/frontend" run build
rsync -a "${ROOT_DIR}/frontend/.next/standalone/" "${RELEASE_DIR}/frontend/"
mkdir -p "${RELEASE_DIR}/frontend/.next"
rsync -a "${ROOT_DIR}/frontend/.next/static/" "${RELEASE_DIR}/frontend/.next/static/"
if [[ -d "${ROOT_DIR}/frontend/public" ]]; then
  rsync -a "${ROOT_DIR}/frontend/public/" "${RELEASE_DIR}/frontend/public/"
fi

"${RELEASE_DIR}/backend/.venv/bin/python" -c \
  "import fastapi, sqlalchemy, uvicorn; print('Python runtime verified')"

cat >"${RELEASE_DIR}/manifest.json" <<EOF
{
  "release": "${RELEASE}",
  "git_revision": "$(git -C "${ROOT_DIR}" rev-parse HEAD)",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "api_url": "${API_URL}"
}
EOF
chmod -R go-w "${RELEASE_DIR}"

echo "[build][ok] ${RELEASE}"
printf '%s\n' "${RELEASE}"
