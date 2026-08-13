"""Authentication for chat and OpenAI-compatible endpoints (JWT or API key)."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.models.db import User
from app.security.api_keys import API_KEY_PREFIX, lookup_api_key
from app.security.auth import decode_access_token
from app.security.tenant import enforce_tenant_access


def get_chat_principal(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict:
    """
    Resolve caller from Bearer JWT or ctxo_ API key.
    Returns dict with id, email, tenant_ids, and optional api_key record fields.
    """
    settings = get_settings()
    if settings.auth_disabled:
        return get_current_user(authorization=authorization, db=db)

    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    token = authorization.replace("Bearer ", "", 1).strip()

    if token.startswith(API_KEY_PREFIX):
        api_key = lookup_api_key(db, token)
        if api_key is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
        return {
            "id": api_key.user_id,
            "email": f"api-key:{api_key.key_prefix}",
            "tenant_ids": [api_key.tenant_id],
            "auth_type": "api_key",
            "api_key_tenant_id": api_key.tenant_id,
            "api_key_project_id": api_key.project_id,
        }

    try:
        payload = decode_access_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    user_id = int(payload.get("uid", 0))
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    return {
        "id": user.id,
        "email": user.email,
        "tenant_ids": [t.id for t in user.tenants],
        "auth_type": "jwt",
        "api_key_tenant_id": None,
        "api_key_project_id": None,
    }


def resolve_tenant_project(
    principal: dict,
    tenant_id_header: int | None,
    project_id_header: int | None,
) -> tuple[int, int | None]:
    """Resolve tenant/project from API key scope or required headers."""
    if principal.get("auth_type") == "api_key":
        tenant_id = principal["api_key_tenant_id"]
        key_project_id = principal.get("api_key_project_id")

        if tenant_id_header is not None and tenant_id_header != tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant mismatch for API key scope",
            )

        if key_project_id is not None:
            if project_id_header is not None and project_id_header != key_project_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Project mismatch for API key scope",
                )
            return tenant_id, key_project_id

        return tenant_id, project_id_header

    if tenant_id_header is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Contexto-Tenant-Id header is required for JWT access",
        )
    enforce_tenant_access(tenant_id_header, principal["tenant_ids"])
    return tenant_id_header, project_id_header
