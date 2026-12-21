"""Celery tasks for running event-driven automations."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from celery import shared_task
from sqlalchemy import select

from app.agents.graph import get_graph
from app.automations.runner import build_automation_query
from app.logging import get_logger
from app.models.db import Automation, AutomationRun, ConnectorInstance, SessionLocal
from app.security.audit import audit_automation_trigger

logger = get_logger(__name__)


def _run_automation_core(automation_id: int, event_type: str, payload: dict[str, Any]) -> None:
    db = SessionLocal()
    run: AutomationRun | None = None
    try:
        automation = db.scalar(select(Automation).where(Automation.id == automation_id))
        if not automation or not automation.enabled:
            return

        connector_instance = db.scalar(
            select(ConnectorInstance).where(ConnectorInstance.id == automation.connector_instance_id)
        )
        if not connector_instance:
            return
        audit_automation_trigger(
            db,
            actor_id=automation.id,
            tenant_id=automation.tenant_id,
            project_id=automation.project_id,
            resource_id=str(automation.id),
            metadata={"event_type": event_type},
        )
        if connector_instance.tenant_id != automation.tenant_id:
            logger.warning(
                "automation_tenant_mismatch",
                automation_id=automation_id,
                automation_tenant_id=automation.tenant_id,
                connector_tenant_id=connector_instance.tenant_id,
            )
            return

        trigger_summary, input_text = build_automation_query(event_type, payload)

        run = AutomationRun(
            automation_id=automation.id,
            tenant_id=automation.tenant_id,
            status="running",
            trigger_summary=trigger_summary,
            input_text=input_text,
            started_at=datetime.now(UTC),
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        graph = get_graph()
        result = graph.invoke(
            {
                "message": input_text,
                "tenant_id": automation.tenant_id,
                "project_id": automation.project_id,
                "chat_history": [],
                "attachments": [],
                "agent_mode": automation.agent_mode,
                "research_mode": False,
                "suppress_clarification": True,
            }
        )

        if result.get("error_node"):
            run.status = "failed"
            run.error_message = f"Graph failed at node '{result.get('error_node')}'"
        else:
            run.status = "completed"
            retrieved = result.get("retrieved_chunks") or []
            final_answer = result.get("final_answer") or {}
            run.output = {
                "agent_mode": result.get("agent_mode", automation.agent_mode),
                "mode_summary": result.get("mode_summary"),
                "final_answer": final_answer,
                "verification": result.get("verification"),
                "agent_steps": result.get("agent_steps", []),
                "node_timings": result.get("node_timings", {}),
                "evidence_chunk_ids": [str(chunk.get("id")) for chunk in retrieved if chunk.get("id")],
                "citations": final_answer.get("citations") or result.get("citations") or [],
            }
        run.completed_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:
        logger.exception("automation_run_failed", automation_id=automation_id, event_type=event_type)
        try:
            if run:
                run = db.scalar(select(AutomationRun).where(AutomationRun.id == run.id))
                if run:
                    run.status = "failed"
                    run.error_message = str(exc)[:1000]
                    run.completed_at = datetime.now(UTC)
                    db.commit()
        except Exception:
            pass
        raise
    finally:
        db.close()


def run_automation_background(automation_id: int, event_type: str, payload: dict[str, Any]) -> None:
    """FastAPI BackgroundTasks fallback when Celery is disabled."""
    _run_automation_core(automation_id, event_type, payload)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=3,
    acks_late=True,
    expires=3600,
)
def run_automation(self, automation_id: int, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    _run_automation_core(automation_id, event_type, payload)
    return {"status": "completed", "automation_id": automation_id, "event_type": event_type}

