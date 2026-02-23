from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import Project, Tenant
from app.models.schemas import ProjectOut, TenantOut


router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[TenantOut])
def list_tenants(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[TenantOut]:
    tenants = db.scalars(select(Tenant).where(Tenant.id.in_(current_user["tenant_ids"]))).all()
    return [TenantOut(id=t.id, name=t.name) for t in tenants]


@router.get("/{tenant_id}/projects", response_model=list[ProjectOut])
def list_projects(tenant_id: int, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ProjectOut]:
    if tenant_id not in current_user["tenant_ids"]:
        return []
    projects = db.scalars(select(Project).where(Project.tenant_id == tenant_id)).all()
    return [ProjectOut(id=p.id, tenant_id=p.tenant_id, name=p.name) for p in projects]
