from collections.abc import Generator

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.db import SessionLocal, Tenant, User
from app.security.auth import decode_access_token
from app.security.membership import load_tenant_roles
from app.security.rbac import ROLE_ADMIN
from app.security.tenant import enforce_tenant_access


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_dev_user(db: Session) -> dict:
    """Return a dev user with access to all tenants when auth is disabled."""
    all_tenant_ids = [t.id for t in db.scalars(select(Tenant)).all()]
    user = db.scalar(select(User).order_by(User.id))
    user_id = user.id if user else 1
    return {
        "id": user_id,
        "email": user.email if user else "dev@localhost",
        "tenant_ids": all_tenant_ids,
        "tenant_roles": {tid: ROLE_ADMIN for tid in all_tenant_ids},
    }


def get_current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    if settings.auth_disabled:
        return _get_dev_user(db)

    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    token = authorization.replace("Bearer ", "", 1)
    try:
        payload = decode_access_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    user_id = int(payload.get("uid", 0))
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    tenant_roles = load_tenant_roles(db, user.id)
    return {
        "id": user.id,
        "email": user.email,
        "tenant_ids": [t.id for t in user.tenants],
        "tenant_roles": tenant_roles,
    }


def require_tenant_access(tenant_id: int, current_user: dict = Depends(get_current_user)) -> int:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    return tenant_id
