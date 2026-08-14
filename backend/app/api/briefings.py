"""Briefings API — personal Morning Focus / End-of-Day schedules and runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.briefings.runner import run_briefing_generation
from app.briefings.schedule import compute_next_run_at, validate_timezone
from app.models.db import BriefingDefinition, BriefingRun, Project, UserExternalIdentity
from app.models.schemas import (
    BriefingCreate,
    BriefingOut,
    BriefingRunOut,
    BriefingUpdate,
    ExternalIdentityOut,
    ExternalIdentityUpsert,
)
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/briefings", tags=["briefings"])


def _briefing_to_out(briefing: BriefingDefinition) -> BriefingOut:
    return BriefingOut(
        id=briefing.id,
        owner_user_id=briefing.owner_user_id,
        tenant_id=briefing.tenant_id,
        name=briefing.name,
        briefing_type=briefing.briefing_type,
        project_ids=briefing.project_ids,
        schedule_time=briefing.schedule_time,
        timezone=briefing.timezone,
        enabled=briefing.enabled,
        next_run_at=briefing.next_run_at,
        last_evidence_cursor_at=briefing.last_evidence_cursor_at,
        created_at=briefing.created_at,
        updated_at=briefing.updated_at,
    )


def _run_to_out(run: BriefingRun) -> BriefingRunOut:
    return BriefingRunOut(
        id=run.id,
        briefing_id=run.briefing_id,
        tenant_id=run.tenant_id,
        owner_user_id=run.owner_user_id,
        status=run.status,
        window_start=run.window_start,
        window_end=run.window_end,
        input_text=run.input_text,
        output=run.output,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


def _validate_projects(db: Session, tenant_id: int, project_ids: list[int]) -> None:
    if not project_ids:
        raise HTTPException(status_code=422, detail="project_ids must not be empty")
    found = list(
        db.scalars(
            select(Project).where(Project.tenant_id == tenant_id, Project.id.in_(project_ids))
        ).all()
    )
    found_ids = {p.id for p in found}
    missing = [pid for pid in project_ids if pid not in found_ids]
    if missing:
        raise HTTPException(status_code=422, detail=f"Invalid project_ids for tenant: {missing}")


def _get_owned_briefing(
    db: Session,
    briefing_id: int,
    current_user: dict,
) -> BriefingDefinition:
    briefing = db.scalar(select(BriefingDefinition).where(BriefingDefinition.id == briefing_id))
    if not briefing:
        raise HTTPException(status_code=404, detail="Briefing not found")
    enforce_tenant_access(briefing.tenant_id, current_user["tenant_ids"])
    if briefing.owner_user_id != current_user["id"]:
        raise HTTPException(status_code=403, detail="Not the briefing owner")
    return briefing


@router.get("/identities", response_model=list[ExternalIdentityOut])
def list_identities(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ExternalIdentityOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    rows = db.scalars(
        select(UserExternalIdentity).where(
            UserExternalIdentity.tenant_id == tenant_id,
            UserExternalIdentity.user_id == current_user["id"],
        )
    ).all()
    return [ExternalIdentityOut.model_validate(row) for row in rows]


@router.put("/identities", response_model=list[ExternalIdentityOut])
def upsert_identities(
    payload: ExternalIdentityUpsert,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ExternalIdentityOut]:
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])
    seen_providers: set[str] = set()
    for binding in payload.identities:
        if binding.provider in seen_providers:
            raise HTTPException(status_code=422, detail=f"Duplicate provider: {binding.provider}")
        seen_providers.add(binding.provider)

    existing = {
        row.provider: row
        for row in db.scalars(
            select(UserExternalIdentity).where(
                UserExternalIdentity.tenant_id == payload.tenant_id,
                UserExternalIdentity.user_id == current_user["id"],
            )
        ).all()
    }
    keep = {b.provider for b in payload.identities}
    for provider, row in list(existing.items()):
        if provider not in keep:
            db.delete(row)

    for binding in payload.identities:
        row = existing.get(binding.provider)
        if row:
            row.external_actor_id = binding.external_actor_id
        else:
            db.add(
                UserExternalIdentity(
                    user_id=current_user["id"],
                    tenant_id=payload.tenant_id,
                    provider=binding.provider,
                    external_actor_id=binding.external_actor_id,
                )
            )
    db.commit()
    rows = db.scalars(
        select(UserExternalIdentity).where(
            UserExternalIdentity.tenant_id == payload.tenant_id,
            UserExternalIdentity.user_id == current_user["id"],
        )
    ).all()
    return [ExternalIdentityOut.model_validate(row) for row in rows]


@router.get("", response_model=list[BriefingOut])
def list_briefings(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BriefingOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    rows = db.scalars(
        select(BriefingDefinition)
        .where(
            BriefingDefinition.tenant_id == tenant_id,
            BriefingDefinition.owner_user_id == current_user["id"],
        )
        .order_by(BriefingDefinition.created_at.desc())
    ).all()
    return [_briefing_to_out(row) for row in rows]


@router.post("", response_model=BriefingOut)
def create_briefing(
    payload: BriefingCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BriefingOut:
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])
    try:
        validate_timezone(payload.timezone)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _validate_projects(db, payload.tenant_id, payload.project_ids)

    briefing = BriefingDefinition(
        owner_user_id=current_user["id"],
        tenant_id=payload.tenant_id,
        name=payload.name,
        briefing_type=payload.briefing_type,
        schedule_time=payload.schedule_time,
        timezone=payload.timezone,
        enabled=payload.enabled,
        next_run_at=compute_next_run_at(
            schedule_time=payload.schedule_time,
            timezone_name=payload.timezone,
        )
        if payload.enabled
        else None,
    )
    briefing.project_ids = payload.project_ids
    db.add(briefing)
    db.commit()
    db.refresh(briefing)
    return _briefing_to_out(briefing)


@router.get("/{briefing_id}", response_model=BriefingOut)
def get_briefing(
    briefing_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BriefingOut:
    return _briefing_to_out(_get_owned_briefing(db, briefing_id, current_user))


@router.patch("/{briefing_id}", response_model=BriefingOut)
def update_briefing(
    briefing_id: int,
    payload: BriefingUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BriefingOut:
    briefing = _get_owned_briefing(db, briefing_id, current_user)
    data = payload.model_dump(exclude_unset=True)
    if "timezone" in data:
        try:
            validate_timezone(data["timezone"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "project_ids" in data and data["project_ids"] is not None:
        _validate_projects(db, briefing.tenant_id, data["project_ids"])
        briefing.project_ids = data.pop("project_ids")
    for key, value in data.items():
        setattr(briefing, key, value)

    schedule_time = briefing.schedule_time
    timezone_name = briefing.timezone
    if briefing.enabled:
        briefing.next_run_at = compute_next_run_at(
            schedule_time=schedule_time,
            timezone_name=timezone_name,
        )
    else:
        briefing.next_run_at = None

    db.commit()
    db.refresh(briefing)
    return _briefing_to_out(briefing)


@router.delete("/{briefing_id}")
def delete_briefing(
    briefing_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    briefing = _get_owned_briefing(db, briefing_id, current_user)
    db.delete(briefing)
    db.commit()
    return {"status": "deleted"}


@router.get("/{briefing_id}/runs", response_model=list[BriefingRunOut])
def list_runs(
    briefing_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BriefingRunOut]:
    _get_owned_briefing(db, briefing_id, current_user)
    rows = db.scalars(
        select(BriefingRun)
        .where(BriefingRun.briefing_id == briefing_id)
        .order_by(BriefingRun.started_at.desc())
        .limit(100)
    ).all()
    return [_run_to_out(row) for row in rows]


@router.post("/{briefing_id}/run", response_model=BriefingRunOut)
def trigger_run(
    briefing_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BriefingRunOut:
    briefing = _get_owned_briefing(db, briefing_id, current_user)
    run = run_briefing_generation(db, briefing=briefing, force=False)
    return _run_to_out(run)
