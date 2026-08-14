"""Citation-backed personal briefing generation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.synthesis import (
    INSUFFICIENT_EVIDENCE_RESPONSE,
    _build_citations_from_ids,
    _build_evidence_with_ids,
    _parse_synthesis_response,
)
from app.briefings.schedule import default_evidence_window
from app.config import get_settings
from app.llm.factory import get_chat_llm
from app.logging import get_logger
from app.models.db import BriefingDefinition, BriefingRun, Project, UserExternalIdentity
from app.vectordb.search import scroll_activity_chunks

logger = get_logger(__name__)

ACTIVITY_SOURCE_TYPES = [
    "jira_issue",
    "github_issue",
    "github_pr",
    "github_commit",
    "slack_message",
]

MORNING_CONTRACT = """Produce a Morning Focus briefing grouped by project.
Sections per project:
1. Recent changes (overnight)
2. Unresolved assigned work
3. Blockers
4. Suggested focus for today

Rules:
- Only claim work supported by EVIDENCE items.
- Cite evidence IDs for every concrete claim.
- If a project has no evidence, write "No evidence found for this project in the window."
- Never invent completed work or priorities.
"""

EOD_CONTRACT = """Produce an End-of-Day Review briefing grouped by project.
Sections per project:
1. Completed
2. Progressed
3. Blocked
4. Unfinished
5. Suggested focus for tomorrow

Rules:
- Only claim work supported by EVIDENCE items.
- Cite evidence IDs for every concrete claim.
- If a project has no evidence, write "No evidence found for this project in the window."
- Never invent completed work or priorities.
"""


def _identity_filters(identities: list[UserExternalIdentity]) -> dict[str, list[str]]:
    actor_ids: list[str] = []
    actor_logins: list[str] = []
    assignee_ids: list[str] = []
    assignee_logins: list[str] = []
    for identity in identities:
        value = identity.external_actor_id.strip()
        if not value:
            continue
        actor_ids.append(value)
        actor_logins.append(value)
        assignee_ids.append(value)
        assignee_logins.append(value)
    return {
        "actor_ids": actor_ids,
        "actor_logins": actor_logins,
        "assignee_ids": assignee_ids,
        "assignee_logins": assignee_logins,
    }


def gather_project_evidence(
    *,
    tenant_id: int,
    project_id: int,
    window_start: datetime,
    window_end: datetime,
    identities: list[UserExternalIdentity],
    limit: int = 80,
) -> list[dict]:
    filters = _identity_filters(identities)
    if not any(filters.values()):
        return []
    return scroll_activity_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        updated_after=window_start,
        updated_before=window_end,
        actor_ids=filters["actor_ids"] or None,
        actor_logins=filters["actor_logins"] or None,
        assignee_ids=filters["assignee_ids"] or None,
        assignee_logins=filters["assignee_logins"] or None,
        source_types=ACTIVITY_SOURCE_TYPES,
        limit=limit,
    )


def build_briefing_prompt(
    *,
    briefing_type: str,
    project_sections: list[dict[str, Any]],
    evidence: list[dict],
    identity_notes: list[str],
) -> str:
    contract = MORNING_CONTRACT if briefing_type == "morning_focus" else EOD_CONTRACT
    label = "Morning Focus" if briefing_type == "morning_focus" else "End-of-Day Review"
    projects_blob = json.dumps(project_sections, indent=2)
    evidence_blob = json.dumps(evidence, indent=2)
    notes = "\n".join(f"- {n}" for n in identity_notes) if identity_notes else "- none"
    return (
        f"Briefing type: {label}\n\n"
        f"{contract}\n\n"
        f"Identity setup notes:\n{notes}\n\n"
        f"Projects:\n{projects_blob}\n\n"
        f"EVIDENCE (cite by id only):\n{evidence_blob}\n\n"
        "Return plain markdown answer first, then ___CITATIONS_JSON___ and JSON with "
        '{"citation_ids": ["..."], "confidence": 0.0-1.0}.'
    )


def synthesize_briefing(
    *,
    briefing_type: str,
    chunks: list[dict],
    project_sections: list[dict[str, Any]],
    identity_notes: list[str],
) -> dict[str, Any]:
    settings = get_settings()
    if not chunks:
        return {
            "answer": INSUFFICIENT_EVIDENCE_RESPONSE,
            "confidence": 0.0,
            "citations": [],
            "used_general_knowledge": False,
            "project_sections": project_sections,
            "identity_notes": identity_notes,
        }

    evidence, lookup = _build_evidence_with_ids(chunks)
    prompt = build_briefing_prompt(
        briefing_type=briefing_type,
        project_sections=project_sections,
        evidence=evidence,
        identity_notes=identity_notes,
    )
    llm = get_chat_llm(settings, temperature=0.1)
    response = llm.invoke(
        [
            SystemMessage(
                content=(
                    "You are Contexto's personal briefing synthesizer. "
                    "Stay citation-bound. Do not invent work."
                )
            ),
            HumanMessage(content=prompt),
        ]
    )
    content = response.content if isinstance(response.content, str) else str(response.content)
    parsed = _parse_synthesis_response(content, evidence, settings)
    citations = _build_citations_from_ids(
        parsed.citation_ids,
        lookup,
        settings.rag_max_citations,
    )
    return {
        "answer": parsed.answer,
        "confidence": parsed.confidence,
        "citations": citations,
        "used_general_knowledge": False,
        "project_sections": project_sections,
        "identity_notes": identity_notes,
        "citation_ids": parsed.citation_ids,
    }


def run_briefing_generation(
    db: Session,
    *,
    briefing: BriefingDefinition,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    force: bool = False,
) -> BriefingRun:
    """Create or reuse a BriefingRun and generate citation-backed output."""
    now = datetime.now(UTC).replace(tzinfo=None)
    end = window_end.replace(tzinfo=None) if window_end and window_end.tzinfo else (window_end or now)
    start, end = (
        (window_start.replace(tzinfo=None), end)
        if window_start is not None
        else default_evidence_window(
            briefing_type=briefing.briefing_type,
            window_end=end,
            last_cursor=briefing.last_evidence_cursor_at,
        )
    )

    existing = db.scalar(
        select(BriefingRun).where(
            BriefingRun.briefing_id == briefing.id,
            BriefingRun.window_start == start,
            BriefingRun.window_end == end,
        )
    )
    if existing and not force:
        if existing.status in {"completed", "running", "queued"}:
            return existing

    run = existing or BriefingRun(
        briefing_id=briefing.id,
        tenant_id=briefing.tenant_id,
        owner_user_id=briefing.owner_user_id,
        window_start=start,
        window_end=end,
        status="running",
        started_at=now,
    )
    if existing:
        run.status = "running"
        run.error_message = None
        run.started_at = now
        run.completed_at = None
    else:
        db.add(run)
    db.commit()
    db.refresh(run)

    identities = list(
        db.scalars(
            select(UserExternalIdentity).where(
                UserExternalIdentity.user_id == briefing.owner_user_id,
                UserExternalIdentity.tenant_id == briefing.tenant_id,
            )
        ).all()
    )
    providers = {i.provider for i in identities}
    identity_notes: list[str] = []
    for provider in ("jira", "github", "slack"):
        if provider not in providers:
            identity_notes.append(
                f"No {provider} identity mapped; {provider} activity omitted from personal claims."
            )

    projects = list(
        db.scalars(
            select(Project).where(
                Project.tenant_id == briefing.tenant_id,
                Project.id.in_(briefing.project_ids or [-1]),
            )
        ).all()
    )
    project_by_id = {p.id: p for p in projects}

    all_chunks: list[dict] = []
    project_sections: list[dict[str, Any]] = []
    for project_id in briefing.project_ids:
        project = project_by_id.get(project_id)
        name = project.name if project else f"project:{project_id}"
        chunks = gather_project_evidence(
            tenant_id=briefing.tenant_id,
            project_id=project_id,
            window_start=start,
            window_end=end,
            identities=identities,
        )
        for chunk in chunks:
            payload = chunk.setdefault("payload", {})
            payload["project_name"] = name
            payload["project_id"] = str(project_id)
            payload["tenant_id"] = str(briefing.tenant_id)
        project_sections.append(
            {
                "project_id": project_id,
                "project_name": name,
                "evidence_count": len(chunks),
            }
        )
        all_chunks.extend(chunks)

    input_text = (
        f"{briefing.briefing_type} for projects {briefing.project_ids} "
        f"window {start.isoformat()} → {end.isoformat()}"
    )
    run.input_text = input_text

    try:
        if not identities:
            output = {
                "answer": (
                    "No external identities configured. Map your Jira/GitHub/Slack IDs "
                    "under Briefings → Identities, then run again."
                ),
                "confidence": 0.0,
                "citations": [],
                "used_general_knowledge": False,
                "project_sections": project_sections,
                "identity_notes": identity_notes,
            }
        else:
            output = synthesize_briefing(
                briefing_type=briefing.briefing_type,
                chunks=all_chunks,
                project_sections=project_sections,
                identity_notes=identity_notes,
            )
        run.output = {
            "briefing_type": briefing.briefing_type,
            "final_answer": output,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
        }
        run.status = "completed"
        run.completed_at = datetime.now(UTC).replace(tzinfo=None)
        briefing.last_evidence_cursor_at = end
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        logger.exception("briefing_generation_failed", briefing_id=briefing.id, run_id=run.id)
        run.status = "failed"
        run.error_message = str(exc)[:1000]
        run.completed_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        db.refresh(run)
        return run
