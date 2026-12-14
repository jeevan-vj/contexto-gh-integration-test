"""Resolve MCP API keys from the environment or a local tenant key file."""

from __future__ import annotations

import os
from pathlib import Path


def load_env_value(path: Path, name: str) -> str:
    """Return one assignment from a dotenv file. Missing file or key yields ""."""
    if not path.is_file():
        return ""
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


def load_tenant_api_keys(path: Path) -> dict[int, str]:
    """Parse `tenant_id=ctxo_...` lines. Comments, blanks, and malformed lines are ignored."""
    if not path.is_file():
        return {}
    mapping: dict[int, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        tenant_raw, secret = line.split("=", 1)
        tenant_raw = tenant_raw.strip()
        secret = secret.strip().strip('"').strip("'")
        if not tenant_raw.isdigit() or not secret:
            continue
        mapping[int(tenant_raw)] = secret
    return mapping


def api_key_for_tenant(tenant_id: int) -> str:
    """Key for this tenant from CONTEXTO_API_KEYS_FILE, else CONTEXTO_API_KEY."""
    path = os.environ.get("CONTEXTO_API_KEYS_FILE", "").strip()
    if path:
        mapped = load_tenant_api_keys(Path(path)).get(tenant_id, "")
        if mapped:
            return mapped
    return os.environ.get("CONTEXTO_API_KEY", "").strip()
