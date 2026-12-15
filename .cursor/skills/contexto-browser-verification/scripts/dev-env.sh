#!/usr/bin/env bash
# Run a command from backend/ against the isolated dev stack (Postgres 5433, Qdrant 6334, Redis 6380).
# backend/.env points at the production ports, so never run backend scripts without this wrapper.
# Usage: bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh python -m scripts.e2e_ui_fixture count 10 11
set -eo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
source "$ROOT_DIR/scripts/dev-common.sh"
set -a
[[ -f "$ROOT_DIR/.env" ]] && source "$ROOT_DIR/.env"
[[ -f "$ROOT_DIR/backend/.env" ]] && source "$ROOT_DIR/backend/.env"
set +a
apply_dev_runtime_overrides

cd "$ROOT_DIR/backend"
source .venv/bin/activate
exec "$@"
