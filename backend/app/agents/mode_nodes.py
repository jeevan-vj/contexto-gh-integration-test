"""Mode-specific routing and post-processing nodes."""

from __future__ import annotations

import re

from langgraph.config import get_config

from app.agents.modes import AgentMode, get_agent_mode_from_state
from app.agents.state import AgentState
from app.agents.stream_events import emit_agent_step, get_stream_queue
from app.config import get_settings


def _append_agent_step(state: AgentState, step: str, detail: str, data: dict | None = None) -> None:
    steps = list(state.get("agent_steps") or [])
    steps.append(
        {
            "step": step,
            "detail": detail,
            "data": data,
            "mode": get_agent_mode_from_state(state),
            "step_kind": "mode",
        }
    )
    state["agent_steps"] = steps


def _emit_step(state: AgentState, step: str, detail: str, data: dict | None = None) -> None:
    try:
        stream_queue = get_stream_queue(get_config())
    except Exception:
        stream_queue = None
    mode = get_agent_mode_from_state(state)
    emit_agent_step(stream_queue, step, detail, data, mode=mode, step_kind="mode")
    _append_agent_step(state, step, detail, data)


def triage_node(state: AgentState) -> AgentState:
    settings = get_settings()
    mode = get_agent_mode_from_state(state)
    if mode != "triage":
        return state
    if state.get("suppress_clarification"):
        state["needs_clarification"] = False
        state["mode_summary"] = {"missing_fields": [], "next_questions": [], "suppress_clarification": True}
        _emit_step(state, "triage", "Headless run skipping clarification and continuing", {"skipped": True})
        return state
    message = str(state.get("message", "")).strip()
    words = [word for word in message.split() if word]
    missing_fields: list[str] = []
    lowered = message.lower()
    # A historical lookup can retrieve the missing version and environment itself.
    if len(words) >= settings.triage_min_question_words and re.search(
        r"\b(?:similar|prior|previous|past|related)(?: past)? (?:incidents?|issues?|tickets?|outages?)\b",
        lowered,
    ):
        state["needs_clarification"] = False
        state["mode_summary"] = {"missing_fields": [], "next_questions": []}
        _emit_step(state, "triage", "Searching for prior resolutions")
        return state
    if len(words) < settings.triage_min_question_words:
        missing_fields.append("issue summary")
    if not any(char.isdigit() for char in message):
        missing_fields.append("error code or version")
    if not any(token in lowered for token in ("prod", "staging", "dev", "mac", "linux", "windows", "browser")):
        missing_fields.append("environment")
    if not any(token in lowered for token in ("expected", "actual", "happens", "failed", "fails", "broken")):
        missing_fields.append("expected vs actual behavior")

    if missing_fields:
        questions = [
            "What exactly is failing, and what did you expect instead?",
            "Which environment is affected (prod/staging/local + platform/version)?",
            "What error message, code, or log line are you seeing?",
            "What changed right before this started?",
            "Can you share one minimal reproduction step sequence?",
        ][: max(3, min(5, len(missing_fields) + 1))]
        state["needs_clarification"] = True
        state["clarification"] = "Before I investigate deeply, please answer:\n- " + "\n- ".join(questions)
        state["mode_summary"] = {"missing_fields": missing_fields, "next_questions": questions}
        _emit_step(
            state,
            "triage",
            "Collected missing incident context before retrieval",
            {"missing_fields": missing_fields, "next_questions": questions},
        )
        return state

    state["needs_clarification"] = False
    state["mode_summary"] = {"missing_fields": [], "next_questions": []}
    _emit_step(state, "triage", "Triage context is sufficient; proceeding to retrieval", {"missing_fields": []})
    return state


def route_after_triage(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "clarify" if state.get("needs_clarification") else "planner"


def mode_router_node(state: AgentState) -> AgentState:
    state["agent_mode"] = get_agent_mode_from_state(state)
    return state


def route_after_mode_router(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    mode = get_agent_mode_from_state(state)
    routes: dict[AgentMode, str] = {
        "pipeline": "mode_passthrough",
        "research": "mode_passthrough",
        "triage": "mode_passthrough",
        "root_cause": "root_cause",
        "fix_plan": "fix_plan",
        "knowledge_gap": "knowledge_gap",
        "policy_compliance": "policy_compliance",
        "incident_commander": "incident_commander",
        "onboarding_tutor": "onboarding_tutor",
    }
    return routes.get(mode, "mode_passthrough")


def mode_passthrough_node(state: AgentState) -> AgentState:
    state["agent_mode"] = get_agent_mode_from_state(state)
    return state


_HEADING_PREFIX = re.compile(r"^#{1,6}\s*")
_STEP_LINE = re.compile(r"^(?:\d+[\).]|[-*])\s+(\S.{11,})$")
_DEFAULT_ROLLBACK = (
    "Revert only the change applied in this plan. "
    "Do not restore an older snapshot unless that snapshot is the approved fix."
)


def _hypothesis_from_snippet(snippet: str) -> str:
    lines: list[str] = []
    for line in snippet.splitlines():
        cleaned = line.replace("**", "").replace("`", "")
        cleaned = _HEADING_PREFIX.sub("", cleaned).strip()
        if cleaned:
            lines.append(cleaned)
    if len(lines) > 1 and not re.search(r"[.!?]$", lines[0]) and len(lines[0]) < 40:
        lines = lines[1:]
    text = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if not text:
        return "Potential dependency or configuration issue"
    sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip()
    if len(sentence) > 160:
        return sentence[:157].rstrip() + "..."
    return sentence


def _steps_from_answer(answer: str) -> list[str]:
    steps: list[str] = []
    for line in answer.splitlines():
        match = _STEP_LINE.match(line.strip())
        if match:
            steps.append(match.group(1).strip())
    return steps[:6]


def root_cause_node(state: AgentState) -> AgentState:
    final_answer = dict(state.get("final_answer") or {})
    citations = final_answer.get("citations") or []
    root_causes: list[dict] = []
    for citation in citations[:3]:
        snippet = str(citation.get("snippet", "")).strip()
        root_causes.append(
            {
                "hypothesis": _hypothesis_from_snippet(snippet),
                "confidence": 0.55,
                "supporting_sources": [citation.get("source_name")],
                "contradicting_sources": [],
            }
        )
    if not root_causes:
        root_causes = [
            {
                "hypothesis": "Insufficient evidence for conclusive root cause",
                "confidence": 0.2,
                "supporting_sources": [],
                "contradicting_sources": [],
            }
        ]
    mode_summary = {"root_causes": root_causes}
    final_answer["root_causes"] = root_causes
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(state, "root_cause", "Generated ranked root-cause hypotheses", {"count": len(root_causes)})
    return state


def fix_plan_node(state: AgentState) -> AgentState:
    final_answer = dict(state.get("final_answer") or {})
    fix_steps = _steps_from_answer(str(final_answer.get("answer") or "")) or [
        "Confirm scope and blast radius using tenant/project-filtered logs and citations.",
        "Apply the smallest reversible change to address the likely root cause.",
        "Run targeted validation checks on impacted flows and monitoring dashboards.",
        "Document incident notes and promote the change with rollback guardrails.",
    ]
    mode_summary = {
        "fix_steps": fix_steps,
        "risk_level": "medium",
        "rollback_plan": _DEFAULT_ROLLBACK,
        "test_plan": [
            "Re-run failing user path and key happy-path flows.",
            "Validate no regressions on adjacent services.",
            "Confirm alert/metric normalization for 30 minutes.",
        ],
    }
    final_answer.update(mode_summary)
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(state, "fix_plan", "Built executable remediation checklist", {"steps": len(fix_steps)})
    return state


def knowledge_gap_node(state: AgentState) -> AgentState:
    settings = get_settings()
    final_answer = dict(state.get("final_answer") or {})
    verification = state.get("verification") or {}
    faithfulness = float(verification.get("faithfulness", 1.0) or 1.0)
    unsupported = verification.get("unsupported_claims") if isinstance(verification.get("unsupported_claims"), list) else []
    missing_from_grade = []
    grade_result = state.get("grade_result") or {}
    if isinstance(grade_result.get("missing_info"), list):
        missing_from_grade = [item for item in grade_result["missing_info"] if isinstance(item, str)]

    should_emit_gap = bool(
        state.get("insufficient_evidence")
        or unsupported
        or faithfulness < settings.rag_verify_faithfulness_threshold
    )

    missing_topics = [*unsupported, *missing_from_grade]
    if not missing_topics and should_emit_gap:
        missing_topics = ["Concrete runbook details for this scenario"]
    missing_topics = missing_topics[:5]

    candidate_sources = [
        "Runbooks and incident postmortems",
        "Policy/SOP docs",
        "Service-specific troubleshooting guides",
    ]
    ingestion_tasks = [
        {
            "tenant_id": state.get("tenant_id"),
            "project_id": state.get("project_id"),
            "task": f"Ingest evidence for: {topic}",
        }
        for topic in missing_topics
    ]

    mode_summary = {
        "missing_topics": missing_topics if should_emit_gap else [],
        "candidate_sources": candidate_sources if should_emit_gap else [],
        "ingestion_tasks": ingestion_tasks if should_emit_gap else [],
    }
    final_answer.update(mode_summary)
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(
        state,
        "knowledge_gap",
        "Compiled knowledge-gap backlog from verification results",
        {"missing_topic_count": len(mode_summary["missing_topics"])},
    )
    return state


def policy_compliance_node(state: AgentState) -> AgentState:
    final_answer = dict(state.get("final_answer") or {})
    citations = final_answer.get("citations") or []
    coverage = len(citations) > 0
    verdict = "policy_grounded" if coverage else "insufficient_policy_evidence"
    exception_required = not coverage
    if not coverage:
        final_answer["answer"] = (
            "Insufficient policy-grounded evidence to provide a compliant answer. "
            "Please ingest or select policy documentation for this tenant/project."
        )
        final_answer["confidence"] = 0.0
        final_answer["used_general_knowledge"] = False
    mode_summary = {"policy_verdict": verdict, "exception_required": exception_required}
    final_answer.update(mode_summary)
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(state, "policy_compliance", "Applied strict policy grounding checks", mode_summary)
    return state


def incident_commander_node(state: AgentState) -> AgentState:
    final_answer = dict(state.get("final_answer") or {})
    citations = final_answer.get("citations") or []
    incident_timeline = [
        {
            "time": f"T+{idx * 5}m",
            "event": str(citation.get("snippet", ""))[:140] or "Observed incident signal",
            "source": citation.get("source_name"),
        }
        for idx, citation in enumerate(citations[:4], start=1)
    ]
    if not incident_timeline:
        incident_timeline = [{"time": "T+0m", "event": "Incident declared", "source": None}]
    top_hypotheses = [
        {"hypothesis": "Recent change introduced regression", "confidence": 0.5},
        {"hypothesis": "Dependency degradation or outage", "confidence": 0.35},
    ]
    next_30_min_plan = [
        "Stabilize customer impact path and confirm mitigation owner.",
        "Validate top two hypotheses with focused logs/metrics queries.",
        "Publish stakeholder update with ETA and next checkpoint.",
    ]
    status_update_draft = (
        "We are actively investigating the incident, mitigation is in progress, and we will share "
        "the next update in 30 minutes."
    )
    mode_summary = {
        "incident_timeline": incident_timeline,
        "top_hypotheses": top_hypotheses,
        "next_30_min_plan": next_30_min_plan,
        "status_update_draft": status_update_draft,
    }
    final_answer.update(mode_summary)
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(state, "incident_commander", "Prepared incident timeline and command plan", {"timeline_events": len(incident_timeline)})
    return state


def onboarding_tutor_node(state: AgentState) -> AgentState:
    final_answer = dict(state.get("final_answer") or {})
    citations = final_answer.get("citations") or []
    recommended_docs = [c.get("source_name") for c in citations[:5] if c.get("source_name")]
    lesson_plan = [
        "Understand system context and core concepts.",
        "Study key workflows with real examples from citations.",
        "Practice troubleshooting scenarios and escalation paths.",
    ]
    quiz_questions = [
        "Which subsystem is most relevant for this workflow and why?",
        "What is the first troubleshooting step when this fails?",
        "Which source should you consult before escalating?",
    ]
    mode_summary = {
        "lesson_plan": lesson_plan,
        "quiz_questions": quiz_questions,
        "recommended_docs": recommended_docs,
    }
    final_answer.update(mode_summary)
    final_answer["mode_summary"] = mode_summary
    state["final_answer"] = final_answer
    state["mode_summary"] = mode_summary
    _emit_step(state, "onboarding_tutor", "Generated guided lesson and quiz", {"recommended_docs": len(recommended_docs)})
    return state
