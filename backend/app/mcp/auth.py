"""MCP tool authentication via tenant-scoped API keys (J5)."""

from __future__ import annotations

import os

from app.config import get_settings
from app.models.db import SessionLocal
from app.security.api_keys import lookup_api_key


def verify_mcp_tenant_access(tenant_id: int) -> str | None:
    """Return an error message if access is denied, else None."""
    settings = get_settings()
    if not settings.mcp_require_api_key:
        return None

    api_key = os.environ.get("CONTEXTO_API_KEY", "").strip()
    if not api_key:
        return "Error: CONTEXTO_API_KEY environment variable is required for MCP access."

    db = SessionLocal()
    try:
        record = lookup_api_key(db, api_key)
        if record is None:
            return "Error: invalid API key."
        if record.tenant_id != tenant_id:
            return "Error: API key is not authorized for this tenant."
    finally:
        db.close()

    return None
