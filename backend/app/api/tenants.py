from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import Project, Tenant, User
from app.models.schemas import CreateProjectRequest, CreateTenantRequest, ProjectOut, TenantOut
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[TenantOut])
def list_tenants(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[TenantOut]:
    tenants = db.scalars(select(Tenant).where(Tenant.id.in_(current_user["tenant_ids"]))).all()
    return [TenantOut(id=t.id, name=t.name) for t in tenants]


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: CreateTenantRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenantOut:
    existing = db.scalar(select(Tenant).where(Tenant.name == payload.name))
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tenant name already exists")

    tenant = Tenant(name=payload.name)
    db.add(tenant)
    db.flush()

    user = db.get(User, current_user["id"])
    user.tenants.append(tenant)
    db.commit()
    db.refresh(tenant)
    return TenantOut(id=tenant.id, name=tenant.name)


@router.get("/{tenant_id}/projects", response_model=list[ProjectOut])
def list_projects(tenant_id: int, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ProjectOut]:
    if tenant_id not in current_user["tenant_ids"]:
        return []
    projects = db.scalars(select(Project).where(Project.tenant_id == tenant_id)).all()
    return [ProjectOut(id=p.id, tenant_id=p.tenant_id, name=p.name) for p in projects]


@router.post("/{tenant_id}/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    tenant_id: int,
    payload: CreateProjectRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    project = Project(tenant_id=tenant_id, name=payload.name)
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectOut(id=project.id, tenant_id=project.tenant_id, name=project.name)
