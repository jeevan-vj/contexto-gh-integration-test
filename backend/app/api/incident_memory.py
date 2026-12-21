from __future__ import annotations

import json
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.chat_persistence import VISIBLE_IN_HISTORY
from app.api.deps import get_current_user, get_db
from app.connectors.crypto import decrypt_auth_data
from app.context_graph.models import extract_github_refs, extract_issue_keys
from app.context_graph.projection import enqueue_context_graph_projection
from app.ingestion.common import upsert_chunks
from app.models.db import (
    Automation,
    AutomationRun,
    ChatMessageDB,
    ChatSession,
    ConnectorInstance,
    IncidentResolution,
)
from app.models.schemas import (
    ApproveAutomationRunRequest,
    ApproveSessionResolutionRequest,
    IncidentResolutionOut,
    SessionResolutionDraftOut,
)
from app.security.audit import audit_external_write, audit_incident_approval
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/incident-memory", tags=["incident-memory"])


def _extract_issue_key(run: AutomationRun) -> str:
    parts = (run.trigger_summary or "").split("/")
    if len(parts) >= 3 and parts[0] == "jira":
        return parts[2]
    return "UNKNOWN"


def _build_summary_dict(run: AutomationRun, issue_key: str) -> dict[str, Any]:
    output = run.output or {}
    final_answer = output.get("final_answer") or {}
    mode_summary = output.get("mode_summary") or {}
    return {
        "issue_key": issue_key,
        "agent_mode": output.get("agent_mode"),
        "answer": str(final_answer.get("answer") or "").strip(),
        "mode_summary": mode_summary,
        "trigger_summary": run.trigger_summary,
        "input_text": run.input_text,
    }


def _build_memory_text(summary: dict[str, Any]) -> str:
    answer = str(summary.get("answer") or summary.get("problem") or "").strip()
    mode_summary = summary.get("mode_summary") or {}
    return (
        "Resolved incident memory\n"
        f"Issue Key: {summary.get('issue_key', 'UNKNOWN')}\n"
        f"Agent Mode: {summary.get('agent_mode', 'pipeline')}\n\n"
        f"Problem:\n{summary.get('problem') or answer or 'No summary available.'}\n\n"
        f"Symptoms:\n{summary.get('symptoms') or []}\n\n"
        f"Environment:\n{summary.get('environment') or ''}\n\n"
        f"Root causes:\n{summary.get('root_causes') or mode_summary.get('root_causes') or []}\n\n"
        f"Fix steps:\n{summary.get('fix_steps') or mode_summary.get('fix_steps') or []}\n\n"
        f"Verification:\n{summary.get('verification') or {}}\n\n"
        f"Resolution Summary:\n{answer or 'No summary available.'}\n\n"
        f"Mode Details:\n{mode_summary}\n"
    )


def _session_scope_mode(session: ChatSession) -> str:
    return getattr(session, "scope_mode", None) or "scoped"


def _load_owned_session(db: Session, session_id: int, current_user: dict) -> ChatSession:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if _session_scope_mode(session) == "all_authorized":
        raise HTTPException(
            status_code=422,
            detail="Generic chat sessions cannot be resolved into memory without a destination scope",
        )
    if session.tenant_id is None:
        raise HTTPException(status_code=422, detail="Scoped session is missing tenant_id")
    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])
    return session


def _parse_json(raw: str | None) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _trace_list(trace: dict[str, Any], key: str) -> list[Any]:
    value = trace.get(key)
    return value if isinstance(value, list) else []


def _ordered_ids(*groups: list[Any]) -> list[str]:
    ids: list[str] = []
    for group in groups:
        for item in group:
            if item and str(item) not in ids:
                ids.append(str(item))
    return ids


def _message_citations(message: ChatMessageDB | None, tenant_id: int | None) -> tuple[list[dict[str, Any]], set[str]]:
    """Citations in the session tenant, plus IDs of citations stamped with another tenant."""
    citations = _parse_json(message.citations_json if message else None)
    if not isinstance(citations, list):
        return [], set()
    in_scope: list[dict[str, Any]] = []
    foreign_ids: set[str] = set()
    for item in citations:
        if not isinstance(item, dict):
            continue
        if item.get("tenant_id") is not None and str(item["tenant_id"]) != str(tenant_id):
            if item.get("id"):
                foreign_ids.add(str(item["id"]))
            continue
        in_scope.append(item)
    return in_scope, foreign_ids


def _session_evidence(
    messages: list[ChatMessageDB], tenant_id: int | None
) -> tuple[set[str], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Chunk IDs and citations the session's assistant messages actually retrieved or cited."""
    allowed_ids: set[str] = set()
    foreign_ids: set[str] = set()
    citations_by_id: dict[str, dict[str, Any]] = {}
    persisted_citations: list[dict[str, Any]] = []
    for message in messages:
        if message.role != "assistant":
            continue
        citations, message_foreign_ids = _message_citations(message, tenant_id)
        foreign_ids |= message_foreign_ids
        for citation in citations:
            persisted_citations.append(citation)
            if citation.get("id"):
                citations_by_id.setdefault(str(citation["id"]), citation)
        trace = _parse_json(message.agent_trace_json)
        if not isinstance(trace, dict):
            trace = {}
        allowed_ids.update(
            _ordered_ids(
                list(citations_by_id),
                _trace_list(trace, "cited_chunk_ids"),
                _trace_list(trace, "retrieved_chunk_ids"),
                _trace_list(trace, "evidence_chunk_ids"),
            )
        )
    return allowed_ids - foreign_ids, citations_by_id, persisted_citations


def _validate_approval_evidence(
    session: ChatSession, payload: ApproveSessionResolutionRequest | None, messages: list[ChatMessageDB]
) -> ApproveSessionResolutionRequest | None:
    """Reject evidence the session never retrieved; replace client citations with persisted ones."""
    if payload is None:
        return None
    allowed_ids, citations_by_id, persisted_citations = _session_evidence(messages, session.tenant_id)
    updates: dict[str, Any] = {}

    if payload.evidence_chunk_ids is not None:
        unknown = [item for item in payload.evidence_chunk_ids if item not in allowed_ids]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"evidence_chunk_ids not retrieved in this session: {unknown}",
            )
        updates["evidence_chunk_ids"] = _ordered_ids(payload.evidence_chunk_ids)

    if payload.citations is not None:
        trusted: list[dict[str, Any]] = []
        for citation in payload.citations:
            citation_id = citation.get("id")
            if citation_id and str(citation_id) in citations_by_id:
                persisted = citations_by_id[str(citation_id)]
            elif not citation_id and citation in persisted_citations:
                persisted = citation
            else:
                raise HTTPException(
                    status_code=422,
                    detail="citations must reference evidence persisted in this session",
                )
            if persisted not in trusted:
                trusted.append(persisted)
        updates["citations"] = trusted

    return payload.model_copy(update=updates) if updates else payload


def _build_session_draft(session: ChatSession, messages: list[ChatMessageDB]) -> dict[str, Any]:
    last_assistant = next(
        (msg for msg in reversed(messages) if msg.role == "assistant" and msg.parent_message_id is None),
        None,
    )
    last_user = next(
        (msg for msg in reversed(messages) if msg.role == "user" and msg.parent_message_id is None),
        None,
    )
    citations, foreign_ids = _message_citations(last_assistant, session.tenant_id)
    trace = _parse_json(last_assistant.agent_trace_json if last_assistant else None) or {}
    if not isinstance(trace, dict):
        trace = {}
    mode_summary = trace.get("mode_summary") if isinstance(trace.get("mode_summary"), dict) else {}
    blob = " ".join(
        part
        for part in (
            last_user.content if last_user else "",
            last_assistant.content if last_assistant else "",
            " ".join(str(item.get("source_name") or "") for item in citations),
        )
        if part
    )
    issue_keys = list(dict.fromkeys([*extract_issue_keys(blob), *extract_github_refs(blob)]))
    evidence_ids = [
        item
        for item in _ordered_ids(
            [item.get("id") for item in citations],
            _trace_list(trace, "cited_chunk_ids"),
            _trace_list(trace, "evidence_chunk_ids"),
        )
        if item not in foreign_ids
    ]
    return {
        "session_id": session.id,
        "tenant_id": session.tenant_id,
        "project_id": session.project_id,
        "problem": (last_user.content if last_user else "")[:2000],
        "symptoms": mode_summary.get("symptoms") or [],
        "environment": str(mode_summary.get("environment") or ""),
        "root_causes": mode_summary.get("root_causes") or [],
        "fix_steps": mode_summary.get("fix_steps") or mode_summary.get("actions") or [],
        "verification": trace.get("verification") if isinstance(trace.get("verification"), dict) else None,
        "issue_key": issue_keys[0] if issue_keys else "UNKNOWN",
        "evidence_chunk_ids": evidence_ids,
        "citations": citations,
        "agent_mode": trace.get("agent_mode") or "pipeline",
        "mode_summary": mode_summary,
        "answer": (last_assistant.content if last_assistant else "")[:4000],
    }


def _merge_draft(base: dict[str, Any], payload: ApproveSessionResolutionRequest | None) -> dict[str, Any]:
    if payload is None:
        return base
    updates = payload.model_dump(exclude_unset=True)
    merged = dict(base)
    merged.update({key: value for key, value in updates.items() if value is not None})
    return merged


def _persist_resolved_incident(
    *,
    incident: IncidentResolution,
    tenant_id: int,
    project_id: int,
    summary: dict[str, Any],
    source_url: str,
) -> None:
    source_name = f"resolved_incident_{incident.id}"
    upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="resolved_incident",
        source_name=source_name,
        source_url=source_url,
        chunks=[
            {
                "text": _build_memory_text(summary),
                "metadata": {
                    "incident_resolution_id": incident.id,
                    "automation_run_id": incident.automation_run_id,
                    "session_id": incident.session_id,
                    "issue_key": summary.get("issue_key") or incident.external_issue_key,
                    "evidence_chunk_ids": summary.get("evidence_chunk_ids") or [],
                    "citations": summary.get("citations") or [],
                    "verification": summary.get("verification"),
                    "mode_summary": summary.get("mode_summary") or {},
                    "problem": summary.get("problem"),
                    "symptoms": summary.get("symptoms") or [],
                    "environment": summary.get("environment") or "",
                    "root_causes": summary.get("root_causes") or [],
                    "fix_steps": summary.get("fix_steps") or [],
                },
            }
        ],
    )
    enqueue_context_graph_projection(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type="resolved_incident",
    )


async def _write_jira_comment(
    db: Session,
    connector_instance: ConnectorInstance,
    issue_key: str,
    comment: str,
) -> None:
    auth = decrypt_auth_data(connector_instance.auth_data_encrypted)
    token = str(auth.get("access_token") or "").strip()
    base_url = str(connector_instance.config.get("base_url") or "").strip().rstrip("/")
    if not token or not base_url:
        raise HTTPException(status_code=400, detail="Jira connector is missing token or base_url")

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            f"{base_url}/rest/api/3/issue/{issue_key}/comment",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json={"body": comment},
        )
    if response.status_code in (401, 403):
        raise HTTPException(status_code=400, detail="Jira write scope missing or connector needs re-auth")
    if response.status_code >= 300:
        raise HTTPException(status_code=502, detail="Failed to publish Jira comment")
    audit_external_write(
        db,
        actor_id=connector_instance.id,
        tenant_id=connector_instance.tenant_id,
        project_id=connector_instance.project_id,
        resource_id=issue_key,
        metadata={"provider": "jira", "kind": "comment"},
    )


@router.post("/automation-runs/{run_id}/approve", response_model=IncidentResolutionOut)
async def approve_automation_run(
    run_id: int,
    payload: ApproveAutomationRunRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IncidentResolutionOut:
    run = db.scalar(select(AutomationRun).where(AutomationRun.id == run_id))
    if not run:
        raise HTTPException(status_code=404, detail="Automation run not found")

    automation = db.scalar(select(Automation).where(Automation.id == run.automation_id))
    if not automation:
        raise HTTPException(status_code=404, detail="Automation not found")
    connector_instance = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == automation.connector_instance_id))
    if not connector_instance:
        raise HTTPException(status_code=404, detail="Connector instance not found")

    enforce_tenant_access(run.tenant_id, current_user["tenant_ids"])

    issue_key = _extract_issue_key(run)
    summary = _build_summary_dict(run, issue_key)
    output = run.output or {}
    summary["evidence_chunk_ids"] = [str(item) for item in (output.get("evidence_chunk_ids") or []) if item]
    summary["citations"] = output.get("citations") or []
    if output.get("verification") is not None:
        summary["verification"] = output.get("verification")
    wrote_jira_comment = False

    comment = payload.comment or str(summary.get("answer") or "Incident guidance generated by Contexto.")
    if payload.publish_to_jira:
        await _write_jira_comment(db, connector_instance, issue_key, comment)
        wrote_jira_comment = True

    incident = db.scalar(
        select(IncidentResolution).where(IncidentResolution.automation_run_id == run.id)
    )
    if incident is None:
        incident = IncidentResolution(
            tenant_id=run.tenant_id,
            project_id=automation.project_id,
            automation_run_id=run.id,
            connector_instance_id=connector_instance.id,
            external_issue_key=issue_key,
            approved_by_user_id=current_user["id"],
        )
        db.add(incident)
    else:
        incident.project_id = automation.project_id
        incident.connector_instance_id = connector_instance.id
        incident.external_issue_key = issue_key
        incident.approved_by_user_id = current_user["id"]
    incident.summary = summary
    db.commit()
    db.refresh(incident)

    source_name = f"resolved_incident_{incident.id}"
    source_url = f"/api/automations/{automation.id}/runs/{run.id}"
    upsert_chunks(
        tenant_id=run.tenant_id,
        project_id=automation.project_id or connector_instance.project_id or 0,
        source_type="resolved_incident",
        source_name=source_name,
        source_url=source_url,
        chunks=[
            {
                "text": _build_memory_text(summary),
                "metadata": {
                    "incident_resolution_id": incident.id,
                    "automation_run_id": run.id,
                    "issue_key": issue_key,
                    "evidence_chunk_ids": summary.get("evidence_chunk_ids") or [],
                    "citations": summary.get("citations") or [],
                    "verification": summary.get("verification"),
                    "mode_summary": summary.get("mode_summary") or {},
                },
            }
        ],
    )
    enqueue_context_graph_projection(
        tenant_id=run.tenant_id,
        project_id=automation.project_id or connector_instance.project_id or 0,
        source_name=source_name,
        source_type="resolved_incident",
    )
    audit_incident_approval(
        db,
        actor_id=int(current_user["id"]),
        tenant_id=run.tenant_id,
        project_id=automation.project_id,
        resource_id=str(incident.id),
        metadata={"issue_key": issue_key, "source": "automation_run"},
    )

    return IncidentResolutionOut(
        id=incident.id,
        automation_run_id=run.id,
        tenant_id=run.tenant_id,
        project_id=automation.project_id,
        external_issue_key=issue_key,
        wrote_jira_comment=wrote_jira_comment,
        source_name=source_name,
        created_at=incident.created_at,
    )


def _completed_session_messages(db: Session, session_id: int) -> list[ChatMessageDB]:
    """User messages plus completed assistant answers; stopped or failed answers never become memory."""
    return list(
        db.scalars(
            select(ChatMessageDB)
            .where(ChatMessageDB.session_id == session_id, VISIBLE_IN_HISTORY)
            .order_by(ChatMessageDB.created_at.asc(), ChatMessageDB.id.asc())
        ).all()
    )


@router.post("/sessions/{session_id}/draft", response_model=SessionResolutionDraftOut)
def draft_session_resolution(
    session_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SessionResolutionDraftOut:
    session = _load_owned_session(db, session_id, current_user)
    messages = _completed_session_messages(db, session.id)
    draft = _build_session_draft(session, messages)
    return SessionResolutionDraftOut.model_validate(draft)


@router.post("/sessions/{session_id}/approve", response_model=IncidentResolutionOut)
def approve_session_resolution(
    session_id: int,
    payload: ApproveSessionResolutionRequest | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IncidentResolutionOut:
    session = _load_owned_session(db, session_id, current_user)
    messages = _completed_session_messages(db, session.id)
    payload = _validate_approval_evidence(session, payload, messages)
    summary = _merge_draft(_build_session_draft(session, messages), payload)
    issue_key = str(summary.get("issue_key") or "UNKNOWN")

    incident = db.scalar(
        select(IncidentResolution).where(
            IncidentResolution.tenant_id == session.tenant_id,
            IncidentResolution.session_id == session.id,
        )
    )
    if incident is None:
        incident = IncidentResolution(
            tenant_id=session.tenant_id,
            project_id=session.project_id,
            automation_run_id=None,
            connector_instance_id=None,
            session_id=session.id,
            external_issue_key=issue_key,
            approved_by_user_id=current_user["id"],
        )
        db.add(incident)
    else:
        incident.project_id = session.project_id
        incident.external_issue_key = issue_key
        incident.approved_by_user_id = current_user["id"]
    incident.summary = summary
    session.is_resolved = True
    db.commit()
    db.refresh(incident)

    _persist_resolved_incident(
        incident=incident,
        tenant_id=session.tenant_id or 0,
        project_id=session.project_id or 0,
        summary=summary,
        source_url=f"/api/sessions/{session.id}",
    )
    session.in_memory = True
    db.commit()
    db.refresh(session)
    db.refresh(incident)
    audit_incident_approval(
        db,
        actor_id=int(current_user["id"]),
        tenant_id=session.tenant_id,
        project_id=session.project_id,
        resource_id=str(incident.id),
        metadata={"issue_key": issue_key, "source": "session"},
    )

    return IncidentResolutionOut(
        id=incident.id,
        automation_run_id=None,
        session_id=session.id,
        tenant_id=session.tenant_id or 0,
        project_id=session.project_id,
        external_issue_key=issue_key,
        source_name=f"resolved_incident_{incident.id}",
        in_memory=True,
        created_at=incident.created_at,
    )
