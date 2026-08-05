"""Automation API — manage event-driven agent rules and run history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import Automation, AutomationRun, ConnectorInstance
from app.models.schemas import AutomationCreate, AutomationOut, AutomationRunOut, AutomationUpdate
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/automations", tags=["automations"])

SUPPORTED_EVENTS_BY_CONNECTOR: dict[str, list[str]] = {
    "github": ["issues"],
    "jira": ["jira:issue_created", "jira:issue_updated", "jira:comment_created"],
}


def _automation_to_out(automation: Automation) -> AutomationOut:
    return AutomationOut(
        id=automation.id,
        tenant_id=automation.tenant_id,
        project_id=automation.project_id,
        connector_instance_id=automation.connector_instance_id,
        name=automation.name,
        event_type=automation.event_type,
        event_filter=automation.event_filter,
        agent_mode=automation.agent_mode,
        enabled=automation.enabled,
        created_at=automation.created_at,
        updated_at=automation.updated_at,
    )


def _automation_run_to_out(run: AutomationRun) -> AutomationRunOut:
    return AutomationRunOut(
        id=run.id,
        automation_id=run.automation_id,
        tenant_id=run.tenant_id,
        status=run.status,
        trigger_summary=run.trigger_summary,
        input_text=run.input_text,
        output=run.output,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


@router.get("/event-catalog")
def event_catalog() -> dict[str, list[str]]:
    return SUPPORTED_EVENTS_BY_CONNECTOR


@router.get("", response_model=list[AutomationOut])
def list_automations(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AutomationOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    automations = db.scalars(
        select(Automation).where(Automation.tenant_id == tenant_id).order_by(Automation.created_at.desc())
    ).all()
    return [_automation_to_out(automation) for automation in automations]


@router.post("", response_model=AutomationOut)
def create_automation(
    payload: AutomationCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationOut:
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])
    connector_instance = db.scalar(
        select(ConnectorInstance).where(ConnectorInstance.id == payload.connector_instance_id)
    )
    if not connector_instance:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    if connector_instance.tenant_id != payload.tenant_id:
        raise HTTPException(status_code=403, detail="Connector instance not in tenant scope")

    supported_events = SUPPORTED_EVENTS_BY_CONNECTOR.get(connector_instance.connector_id, [])
    if payload.event_type not in supported_events:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported event_type '{payload.event_type}' for connector '{connector_instance.connector_id}'",
        )

    automation = Automation(
        tenant_id=payload.tenant_id,
        project_id=connector_instance.project_id,
        connector_instance_id=payload.connector_instance_id,
        name=payload.name,
        event_type=payload.event_type,
        agent_mode=payload.agent_mode,
        enabled=payload.enabled,
    )
    automation.event_filter = payload.event_filter
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return _automation_to_out(automation)


@router.get("/{automation_id}", response_model=AutomationOut)
def get_automation(
    automation_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationOut:
    automation = db.scalar(select(Automation).where(Automation.id == automation_id))
    if not automation:
        raise HTTPException(status_code=404, detail="Automation not found")
    enforce_tenant_access(automation.tenant_id, current_user["tenant_ids"])
    return _automation_to_out(automation)


@router.patch("/{automation_id}", response_model=AutomationOut)
def update_automation(
    automation_id: int,
    payload: AutomationUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationOut:
    automation = db.scalar(select(Automation).where(Automation.id == automation_id))
    if not automation:
        raise HTTPException(status_code=404, detail="Automation not found")
    enforce_tenant_access(automation.tenant_id, current_user["tenant_ids"])

    if payload.name is not None:
        automation.name = payload.name
    if payload.event_type is not None:
        connector_instance = db.scalar(
            select(ConnectorInstance).where(ConnectorInstance.id == automation.connector_instance_id)
        )
        connector_id = connector_instance.connector_id if connector_instance else ""
        supported_events = SUPPORTED_EVENTS_BY_CONNECTOR.get(connector_id, [])
        if payload.event_type not in supported_events:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported event_type '{payload.event_type}' for connector '{connector_id}'",
            )
        automation.event_type = payload.event_type
    if payload.event_filter is not None:
        automation.event_filter = payload.event_filter
    if payload.agent_mode is not None:
        automation.agent_mode = payload.agent_mode
    if payload.enabled is not None:
        automation.enabled = payload.enabled

    db.commit()
    db.refresh(automation)
    return _automation_to_out(automation)


@router.delete("/{automation_id}")
def delete_automation(
    automation_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    automation = db.scalar(select(Automation).where(Automation.id == automation_id))
    if not automation:
        raise HTTPException(status_code=404, detail="Automation not found")
    enforce_tenant_access(automation.tenant_id, current_user["tenant_ids"])
    db.delete(automation)
    db.commit()
    return {"status": "deleted"}


@router.get("/{automation_id}/runs", response_model=list[AutomationRunOut])
def list_automation_runs(
    automation_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AutomationRunOut]:
    automation = db.scalar(select(Automation).where(Automation.id == automation_id))
    if not automation:
        raise HTTPException(status_code=404, detail="Automation not found")
    enforce_tenant_access(automation.tenant_id, current_user["tenant_ids"])
    runs = db.scalars(
        select(AutomationRun)
        .where(AutomationRun.automation_id == automation_id)
        .order_by(AutomationRun.started_at.desc())
        .limit(100)
    ).all()
    return [_automation_run_to_out(run) for run in runs]

