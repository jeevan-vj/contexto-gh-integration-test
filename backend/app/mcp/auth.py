"""MCP tool authentication via tenant-scoped API keys (J5 + MCP-INGEST-1)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from app.config import get_settings
from app.mcp.keys import api_key_for_tenant
from app.models.db import SessionLocal
from app.security.api_keys import lookup_api_key
from app.security.membership import load_tenant_roles
from app.security.rbac import INGEST_MINIMUM_ROLE, ROLE_MEMBER, role_at_least


@dataclass(frozen=True)
class McpAccess:
    """Resolved MCP caller scope after API-key authorization."""

    tenant_id: int
    project_id: int | None
    user_id: int
    api_key_id: int


def verify_mcp_tenant_access(tenant_id: int) -> str | None:
    """Return an error message if access is denied, else None.

    Backward-compatible read-path helper (tenant match only when auth enabled).
    """
    result = authorize_mcp(tenant_id=tenant_id, project_id=None, require_ingest=False)
    if isinstance(result, str):
        return result
    return None


def authorize_mcp(
    *,
    tenant_id: int,
    project_id: int | None = None,
    require_ingest: bool = False,
) -> McpAccess | str:
    """Authorize an MCP call and return effective scope or an ``Error:`` string.

    - Read tools: when ``MCP_REQUIRE_API_KEY`` is false, access is open (local dev).
    - Write/ingest tools: always require an API key owned by a curator/admin.
    - ``CONTEXTO_API_KEYS_FILE`` supplies one key per tenant. ``CONTEXTO_API_KEY``
      is the fallback when that file has no line for the requested tenant.
    - Project-scoped API keys are bound to that project (caller mismatch denied;
      omitted ``project_id`` is auto-bound to the key's project).
    """
    settings = get_settings()
    require_key = require_ingest or settings.mcp_require_api_key

    if not require_key:
        return McpAccess(
            tenant_id=tenant_id,
            project_id=project_id,
            user_id=0,
            api_key_id=0,
        )

    api_key = api_key_for_tenant(tenant_id)
    if not api_key:
        if os.environ.get("CONTEXTO_API_KEYS_FILE", "").strip():
            return (
                f"Error: no API key configured for tenant {tenant_id}. "
                "Add a tenant line to CONTEXTO_API_KEYS_FILE or set CONTEXTO_API_KEY."
            )
        return "Error: CONTEXTO_API_KEY environment variable is required for MCP access."

    db = SessionLocal()
    try:
        record = lookup_api_key(db, api_key)
        if record is None:
            return "Error: invalid API key."
        if record.tenant_id != tenant_id:
            return "Error: API key is not authorized for this tenant."

        effective_project_id = project_id
        if record.project_id is not None:
            if project_id is not None and project_id != record.project_id:
                return "Error: API key is not authorized for this project."
            effective_project_id = record.project_id

        if require_ingest:
            roles = load_tenant_roles(db, record.user_id)
            actual = roles.get(tenant_id, ROLE_MEMBER)
            if not role_at_least(actual, INGEST_MINIMUM_ROLE):
                return (
                    f"Error: ingest requires {INGEST_MINIMUM_ROLE} role for this tenant "
                    f"(current role: {actual})."
                )
            if effective_project_id is None:
                return "Error: project_id is required for ingest."

        return McpAccess(
            tenant_id=record.tenant_id,
            project_id=effective_project_id,
            user_id=record.user_id,
            api_key_id=record.id,
        )
    finally:
        db.close()
