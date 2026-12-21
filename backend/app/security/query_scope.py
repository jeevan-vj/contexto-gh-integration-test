"""Central query-scope resolution for scoped and all-authorized chat."""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models.db import Project, Tenant
from app.security.rbac import allowed_project_ids, enforce_project_access, load_tenant_roles_for_principal
from app.security.tenant import resolve_tenant_project


@dataclass(frozen=True)
class ScopeLabel:
    tenant_id: int
    tenant_name: str
    project_id: int | None = None
    project_name: str | None = None


@dataclass(frozen=True)
class SkippedScope:
    tenant_id: int
    tenant_name: str
    reason: str


@dataclass(frozen=True)
class QueryScope:
    """Resolved, server-derived search authorization for one chat turn."""

    scope_mode: str  # "scoped" | "all_authorized"
    auth_type: str
    tenant_id: int | None
    project_id: int | None
    authorized_tenant_ids: tuple[int, ...]
    searchable_tenant_ids: tuple[int, ...]
    scope_labels: tuple[ScopeLabel, ...] = field(default_factory=tuple)
    skipped_scopes: tuple[SkippedScope, ...] = field(default_factory=tuple)
    tenant_names: dict[int, str] = field(default_factory=dict)
    project_names: dict[int, str] = field(default_factory=dict)
    # None: every project in the resolved tenants. A tuple is the only set Qdrant and
    # the context graph may return.
    allowed_project_ids: tuple[int, ...] | None = None

    @property
    def is_all_authorized(self) -> bool:
        return self.scope_mode == "all_authorized"


def _current_embedding_model(settings: Settings) -> str:
    from app.llm.health import _embedding_model_name  # noqa: PLC0415

    return _embedding_model_name(settings)


def _tenant_embedding_compatible(tenant: Tenant, settings: Settings) -> tuple[bool, str | None]:
    """Return (compatible, skip_reason). Missing metadata is treated as compatible."""
    if not tenant.index_embedding_model:
        return True, None
    current_model = _current_embedding_model(settings)
    if (
        tenant.index_embedding_provider != settings.embedding_provider
        or tenant.index_embedding_model != current_model
    ):
        return False, (
            f"index built with {tenant.index_embedding_provider}/{tenant.index_embedding_model}; "
            f"current is {settings.embedding_provider}/{current_model}"
        )
    return True, None


def _concrete_allowed_project_ids(
    db: Session,
    principal: dict,
    tenants: list[Tenant],
    projects: list[Project],
    roles: dict[int, str],
) -> tuple[int, ...] | None:
    """Union of readable projects. None when every tenant is unrestricted."""
    per_tenant: list[list[int] | None] = []
    for tenant in tenants:
        per_tenant.append(
            allowed_project_ids(
                db,
                user_id=int(principal["id"]),
                tenant_id=tenant.id,
                tenant_roles=roles,
            )
        )
    if all(item is None for item in per_tenant):
        return None
    concrete: set[int] = set()
    projects_by_tenant: dict[int, list[int]] = {}
    for project in projects:
        projects_by_tenant.setdefault(project.tenant_id, []).append(project.id)
    for tenant, allowed in zip(tenants, per_tenant, strict=True):
        if allowed is None:
            concrete.update(projects_by_tenant.get(tenant.id, []))
        else:
            concrete.update(allowed)
    return tuple(sorted(concrete))


def _validate_project_belongs_to_tenant(
    db: Session,
    tenant_id: int,
    project_id: int | None,
) -> None:
    if project_id is None:
        return
    project = db.scalar(select(Project).where(Project.id == project_id))
    if project is None or project.tenant_id != tenant_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="project_id does not belong to tenant_id",
        )


def resolve_query_scope(
    db: Session,
    principal: dict,
    *,
    scope_mode: str = "scoped",
    tenant_id: int | None = None,
    project_id: int | None = None,
    settings: Settings | None = None,
) -> QueryScope:
    """Resolve chat search scope from principal memberships (never trust client lists)."""
    settings = settings or get_settings()
    auth_type = principal.get("auth_type") or "jwt"
    membership_ids = list(principal.get("tenant_ids") or [])

    if scope_mode == "all_authorized":
        if auth_type == "api_key":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="all_authorized scope is not available for API keys",
            )
        if not membership_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized workspaces available for generic chat",
            )
        if tenant_id is not None or project_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="tenant_id and project_id must be omitted for all_authorized scope",
            )

        tenants = list(
            db.scalars(select(Tenant).where(Tenant.id.in_(membership_ids)).order_by(Tenant.id)).all()
        )
        projects = list(
            db.scalars(
                select(Project).where(Project.tenant_id.in_(membership_ids)).order_by(Project.id)
            ).all()
        )
        roles = load_tenant_roles_for_principal(db, principal)
        allowed_ids = _concrete_allowed_project_ids(db, principal, tenants, projects, roles)
        if allowed_ids is not None:
            allowed_set = set(allowed_ids)
            projects = [project for project in projects if project.id in allowed_set]
        tenant_names = {t.id: t.name for t in tenants}
        project_names = {p.id: p.name for p in projects}

        searchable: list[int] = []
        skipped: list[SkippedScope] = []
        labels: list[ScopeLabel] = []
        for tenant in tenants:
            compatible, reason = _tenant_embedding_compatible(tenant, settings)
            if compatible:
                searchable.append(tenant.id)
                labels.append(ScopeLabel(tenant_id=tenant.id, tenant_name=tenant.name))
            else:
                skipped.append(
                    SkippedScope(
                        tenant_id=tenant.id,
                        tenant_name=tenant.name,
                        reason=reason or "embedding mismatch",
                    )
                )

        if not searchable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No embedding-compatible workspaces available for generic chat",
            )

        return QueryScope(
            scope_mode="all_authorized",
            auth_type=auth_type,
            tenant_id=None,
            project_id=None,
            authorized_tenant_ids=tuple(sorted(membership_ids)),
            searchable_tenant_ids=tuple(searchable),
            scope_labels=tuple(labels),
            skipped_scopes=tuple(skipped),
            tenant_names=tenant_names,
            project_names=project_names,
            allowed_project_ids=allowed_ids,
        )

    # scoped mode
    resolved_tenant, resolved_project = resolve_tenant_project(principal, tenant_id, project_id)
    _validate_project_belongs_to_tenant(db, resolved_tenant, resolved_project)
    roles = load_tenant_roles_for_principal(db, principal)
    allowed = enforce_project_access(
        db,
        user_id=int(principal["id"]),
        tenant_id=resolved_tenant,
        project_id=resolved_project,
        tenant_roles=roles,
    )

    tenant = db.scalar(select(Tenant).where(Tenant.id == resolved_tenant))
    tenant_name = tenant.name if tenant else str(resolved_tenant)
    project_name: str | None = None
    if resolved_project is not None:
        project = db.scalar(select(Project).where(Project.id == resolved_project))
        project_name = project.name if project else str(resolved_project)

    return QueryScope(
        scope_mode="scoped",
        auth_type=auth_type,
        tenant_id=resolved_tenant,
        project_id=resolved_project,
        authorized_tenant_ids=(resolved_tenant,),
        searchable_tenant_ids=(resolved_tenant,),
        scope_labels=(
            ScopeLabel(
                tenant_id=resolved_tenant,
                tenant_name=tenant_name,
                project_id=resolved_project,
                project_name=project_name,
            ),
        ),
        skipped_scopes=(),
        tenant_names={resolved_tenant: tenant_name},
        project_names={resolved_project: project_name} if resolved_project and project_name else {},
        allowed_project_ids=None if allowed is None else tuple(allowed),
    )


def filter_chunks_to_authorized(
    chunks: list[dict],
    authorized_tenant_ids: set[int] | tuple[int, ...] | list[int],
) -> list[dict]:
    """Defense-in-depth: drop any chunk whose payload tenant_id is outside the allow-list."""
    allowed = {str(tid) for tid in authorized_tenant_ids}
    if not allowed:
        return []
    single = next(iter(allowed)) if len(allowed) == 1 else None
    filtered: list[dict] = []
    for chunk in chunks:
        payload = dict(chunk.get("payload") or {})
        tenant_raw = payload.get("tenant_id")
        if tenant_raw is None:
            # Single-tenant searches may return legacy/test payloads without tenant_id.
            # Multi-tenant searches must never accept unlabeled chunks.
            if single is None:
                continue
            payload["tenant_id"] = single
            filtered.append({**chunk, "payload": payload})
            continue
        if str(tenant_raw) not in allowed:
            continue
        filtered.append(chunk if payload is chunk.get("payload") else {**chunk, "payload": payload})
    return filtered


def balance_chunks_by_tenant(chunks: list[dict], *, limit: int) -> list[dict]:
    """Round-robin across tenants so one workspace cannot monopolize the candidate set."""
    if limit <= 0 or not chunks:
        return []

    by_tenant: dict[str, list[dict]] = {}
    for chunk in chunks:
        payload = chunk.get("payload") or {}
        tid = str(payload.get("tenant_id") or "unknown")
        by_tenant.setdefault(tid, []).append(chunk)

    for tid in by_tenant:
        by_tenant[tid].sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)

    ordered_tenants = sorted(by_tenant.keys())
    selected: list[dict] = []
    seen_ids: set[str] = set()
    indexes = {tid: 0 for tid in ordered_tenants}

    while len(selected) < limit:
        progressed = False
        for tid in ordered_tenants:
            idx = indexes[tid]
            bucket = by_tenant[tid]
            while idx < len(bucket):
                chunk = bucket[idx]
                idx += 1
                indexes[tid] = idx
                cid = str(chunk.get("id") or "")
                if cid and cid in seen_ids:
                    continue
                if cid:
                    seen_ids.add(cid)
                selected.append(chunk)
                progressed = True
                break
            if len(selected) >= limit:
                break
        if not progressed:
            break

    return selected
