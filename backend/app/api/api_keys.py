"""Tenant API key management."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import ApiKey
from app.security.api_keys import generate_api_key
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api/tenants", tags=["api-keys"])


class CreateApiKeyRequest(BaseModel):
    name: str = Field(default="default", max_length=128)
    project_id: int | None = None


class ApiKeyCreatedOut(BaseModel):
    id: int
    name: str
    tenant_id: int
    project_id: int | None
    key_prefix: str
    api_key: str


class ApiKeyOut(BaseModel):
    id: int
    name: str
    tenant_id: int
    project_id: int | None
    key_prefix: str
    is_active: bool


@router.post("/{tenant_id}/api-keys", response_model=ApiKeyCreatedOut, status_code=status.HTTP_201_CREATED)
def create_api_key(
    tenant_id: int,
    payload: CreateApiKeyRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiKeyCreatedOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    full_key, key_hash, key_prefix = generate_api_key()
    record = ApiKey(
        tenant_id=tenant_id,
        project_id=payload.project_id,
        user_id=current_user["id"],
        name=payload.name,
        key_hash=key_hash,
        key_prefix=key_prefix,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return ApiKeyCreatedOut(
        id=record.id,
        name=record.name,
        tenant_id=record.tenant_id,
        project_id=record.project_id,
        key_prefix=record.key_prefix,
        api_key=full_key,
    )


@router.get("/{tenant_id}/api-keys", response_model=list[ApiKeyOut])
def list_api_keys(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ApiKeyOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    from sqlalchemy import select

    keys = db.scalars(select(ApiKey).where(ApiKey.tenant_id == tenant_id)).all()
    return [
        ApiKeyOut(
            id=k.id,
            name=k.name,
            tenant_id=k.tenant_id,
            project_id=k.project_id,
            key_prefix=k.key_prefix,
            is_active=k.is_active,
        )
        for k in keys
    ]
