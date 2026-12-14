"""Write ~/.contexto/mcp.keys with one curator API key per tenant.

The database engine is created when app.models is imported, so the daily
instance URL is applied before that import.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.mcp.keys import load_env_value, load_tenant_api_keys


def _prime_database_env() -> None:
    if os.environ.get("CONTEXTO_MCP_USE_CHECKOUT_ENV") == "1":
        return
    prod = Path(os.environ.get("CONTEXTO_PROD_ENV_FILE", Path.home() / ".contexto" / "prod" / ".env"))
    if not prod.is_file():
        print(f"Prod env file not found: {prod}", file=sys.stderr)
        sys.exit(1)
    database_url = load_env_value(prod, "DATABASE_URL")
    qdrant_url = load_env_value(prod, "QDRANT_URL")
    if not database_url:
        print(f"DATABASE_URL missing from {prod}", file=sys.stderr)
        sys.exit(1)
    os.environ["DATABASE_URL"] = database_url
    if qdrant_url:
        os.environ["QDRANT_URL"] = qdrant_url


_prime_database_env()

from sqlalchemy import select  # noqa: E402

from app.models.db import ApiKey, SessionLocal, Tenant, user_tenants  # noqa: E402
from app.security.api_keys import generate_api_key, lookup_api_key  # noqa: E402
from app.security.membership import load_tenant_roles  # noqa: E402
from app.security.rbac import ROLE_CURATOR, ROLE_MEMBER, role_at_least  # noqa: E402

KEY_NAME = "cursor-mcp"


def _keys_path() -> Path:
    configured = os.environ.get("CONTEXTO_API_KEYS_FILE", "").strip()
    if configured:
        return Path(configured)
    return Path.home() / ".contexto" / "mcp.keys"


def _owner_id(db, tenant_id: int) -> int | None:
    rows = db.execute(
        select(user_tenants.c.user_id, user_tenants.c.role).where(user_tenants.c.tenant_id == tenant_id)
    ).all()
    owners = [
        int(user_id)
        for user_id, role in rows
        if role_at_least(role or ROLE_MEMBER, ROLE_CURATOR)
    ]
    return min(owners) if owners else None


def _usable(db, tenant_id: int, secret: str) -> bool:
    record = lookup_api_key(db, secret)
    if record is None or not record.is_active:
        return False
    if record.tenant_id != tenant_id or record.project_id is not None:
        return False
    roles = load_tenant_roles(db, record.user_id)
    return role_at_least(roles.get(tenant_id, ROLE_MEMBER), ROLE_CURATOR)


def main() -> None:
    destination = _keys_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    existing = load_tenant_api_keys(destination)
    db = SessionLocal()
    try:
        tenants = db.scalars(select(Tenant).order_by(Tenant.id)).all()
        lines = [
            "# Cursor MCP keys. One tenant-wide curator key per line: tenant_id=ctxo_...",
            "# Created by backend/scripts/bootstrap_cursor_mcp_keys.py",
        ]
        created = 0
        kept = 0
        skipped: list[int] = []
        for tenant in tenants:
            current = existing.get(tenant.id, "")
            if current and _usable(db, tenant.id, current):
                lines.append(f"{tenant.id}={current}")
                kept += 1
                print(f"tenant {tenant.id} kept")
                continue
            owner_id = _owner_id(db, tenant.id)
            if owner_id is None:
                skipped.append(tenant.id)
                print(f"tenant {tenant.id} skipped (no curator or admin)")
                continue
            stale = db.scalars(
                select(ApiKey).where(
                    ApiKey.tenant_id == tenant.id,
                    ApiKey.name == KEY_NAME,
                    ApiKey.is_active.is_(True),
                )
            ).all()
            for row in stale:
                row.is_active = False
            full_key, key_hash, key_prefix = generate_api_key()
            db.add(
                ApiKey(
                    tenant_id=tenant.id,
                    project_id=None,
                    user_id=owner_id,
                    name=KEY_NAME,
                    key_hash=key_hash,
                    key_prefix=key_prefix,
                    is_active=True,
                )
            )
            db.commit()
            lines.append(f"{tenant.id}={full_key}")
            created += 1
            print(f"tenant {tenant.id} created prefix {key_prefix} owner_user_id {owner_id}")
        temporary = destination.with_suffix(".keys.tmp")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(destination)
        os.chmod(destination, 0o600)
        print(f"wrote {destination} created={created} kept={kept} skipped={skipped}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
