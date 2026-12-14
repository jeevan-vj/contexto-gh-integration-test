#!/usr/bin/env bash
# Start the Contexto MCP server against the daily instance.
# Database URL comes from ~/.contexto/prod/.env. API keys come from
# ~/.contexto/mcp.keys. Neither file is written into the git checkout.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
PY="$BACKEND_DIR/.venv/bin/python3"
PROD_ENV="${CONTEXTO_PROD_ENV_FILE:-$HOME/.contexto/prod/.env}"
KEYS_FILE="${CONTEXTO_API_KEYS_FILE:-$HOME/.contexto/mcp.keys}"

export CONTEXTO_PROD_ENV_FILE="$PROD_ENV"
export CONTEXTO_API_KEYS_FILE="$KEYS_FILE"

if [[ ! -x "$PY" ]]; then
  echo "Python venv not found at $PY" >&2
  exit 1
fi

if [[ -f "$PROD_ENV" ]]; then
  eval "$(PYTHONPATH="$BACKEND_DIR" "$PY" -c '
from pathlib import Path
import os
import shlex
from app.mcp.keys import load_env_value
path = Path(os.environ["CONTEXTO_PROD_ENV_FILE"])
database_url = load_env_value(path, "DATABASE_URL")
qdrant_url = load_env_value(path, "QDRANT_URL")
if database_url:
    print("export DATABASE_URL=" + shlex.quote(database_url))
if qdrant_url:
    print("export QDRANT_URL=" + shlex.quote(qdrant_url))
')"
fi

if [[ ! -f "$KEYS_FILE" ]]; then
  echo "Missing $KEYS_FILE" >&2
  echo "Create it with: $PY $BACKEND_DIR/scripts/bootstrap_cursor_mcp_keys.py" >&2
  exit 1
fi

cd "$BACKEND_DIR"
exec "$PY" -m app.mcp_server
