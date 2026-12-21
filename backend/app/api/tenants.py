from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import Project, Tenant, User, user_tenants
from app.models.schemas import (
    CreateProjectRequest,
    CreateTenantRequest,
    ProjectOut,
    TenantOut,
    UpdateMemberRoleRequest,
    UpdateProjectRequest,
)
from app.security.membership import set_user_tenant_role
from app.security.rbac import (
    ADMIN_MINIMUM_ROLE,
    ROLE_MEMBER,
    allowed_project_ids,
    enforce_project_access,
    enforce_tenant_role,
    load_tenant_roles_for_principal,
)
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[TenantOut])
def list_tenants(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[TenantOut]:
    roles = current_user.get("tenant_roles", {})
    tenants = db.scalars(select(Tenant).where(Tenant.id.in_(current_user["tenant_ids"]))).all()
    return [TenantOut(id=t.id, name=t.name, role=roles.get(t.id, ROLE_MEMBER)) for t in tenants]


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
    db.flush()
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=ADMIN_MINIMUM_ROLE)
    )
    db.commit()
    db.refresh(tenant)
    return TenantOut(id=tenant.id, name=tenant.name, role=ADMIN_MINIMUM_ROLE)


def _projects_for_user(db: Session, tenant_id: int, current_user: dict) -> list[Project]:
    projects = list(db.scalars(select(Project).where(Project.tenant_id == tenant_id).order_by(Project.id)).all())
    roles = load_tenant_roles_for_principal(db, current_user)
    allowed = allowed_project_ids(
        db,
        user_id=int(current_user["id"]),
        tenant_id=tenant_id,
        tenant_roles=roles,
    )
    if allowed is None:
        return projects
    allowed_set = set(allowed)
    return [project for project in projects if project.id in allowed_set]


def _project_out(project: Project) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        tenant_id=project.tenant_id,
        name=project.name,
        persona_prompt=project.persona_prompt,
    )


@router.get("/{tenant_id}/projects", response_model=list[ProjectOut])
def list_projects(tenant_id: int, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ProjectOut]:
    if tenant_id not in current_user["tenant_ids"]:
        return []
    return [_project_out(project) for project in _projects_for_user(db, tenant_id, current_user)]


@router.get("/{tenant_id}/projects/{project_id}", response_model=ProjectOut)
def get_project(
    tenant_id: int,
    project_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    project = db.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id))
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    enforce_project_access(
        db,
        user_id=int(current_user["id"]),
        tenant_id=tenant_id,
        project_id=project_id,
        principal=current_user,
    )
    return _project_out(project)


@router.post("/{tenant_id}/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    tenant_id: int,
    payload: CreateProjectRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=ADMIN_MINIMUM_ROLE,
    )

    project = Project(tenant_id=tenant_id, name=payload.name)
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectOut(
        id=project.id,
        tenant_id=project.tenant_id,
        name=project.name,
        persona_prompt=project.persona_prompt,
    )


@router.patch("/{tenant_id}/projects/{project_id}", response_model=ProjectOut)
def update_project(
    tenant_id: int,
    project_id: int,
    payload: UpdateProjectRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=ADMIN_MINIMUM_ROLE,
    )

    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id)
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    if payload.name is not None:
        project.name = payload.name
    if payload.persona_prompt is not None:
        project.persona_prompt = payload.persona_prompt.strip() or None

    db.commit()
    db.refresh(project)
    return ProjectOut(
        id=project.id,
        tenant_id=project.tenant_id,
        name=project.name,
        persona_prompt=project.persona_prompt,
    )


@router.patch("/{tenant_id}/members/{user_id}/role", status_code=status.HTTP_204_NO_CONTENT)
def update_member_role(
    tenant_id: int,
    user_id: int,
    payload: UpdateMemberRoleRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=ADMIN_MINIMUM_ROLE,
    )

    membership = db.execute(
        select(user_tenants).where(
            user_tenants.c.tenant_id == tenant_id,
            user_tenants.c.user_id == user_id,
        )
    ).first()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

    set_user_tenant_role(db, user_id=user_id, tenant_id=tenant_id, role=payload.role)
    db.commit()
