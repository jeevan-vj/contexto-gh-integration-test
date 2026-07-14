"""Mode routing and capability flags for chat agent execution."""

from __future__ import annotations

from typing import Any, Literal, cast


AgentMode = Literal[
    "pipeline",
    "research",
    "triage",
    "root_cause",
    "fix_plan",
    "knowledge_gap",
    "policy_compliance",
    "incident_commander",
    "onboarding_tutor",
]

VALID_AGENT_MODES: set[str] = {
    "pipeline",
    "research",
    "triage",
    "root_cause",
    "fix_plan",
    "knowledge_gap",
    "policy_compliance",
    "incident_commander",
    "onboarding_tutor",
}


def normalize_agent_mode(
    agent_mode: str | None,
    *,
    research_mode: bool = False,
    default_mode: str = "pipeline",
) -> AgentMode:
    if isinstance(agent_mode, str):
        candidate = agent_mode.strip().lower()
        if candidate in VALID_AGENT_MODES:
            return cast(AgentMode, candidate)
    if research_mode:
        return "research"
    if default_mode in VALID_AGENT_MODES:
        return cast(AgentMode, default_mode)
    return "pipeline"


def get_agent_mode_from_state(state: dict[str, Any], *, default_mode: str = "pipeline") -> AgentMode:
    return normalize_agent_mode(
        cast(str | None, state.get("agent_mode")),
        research_mode=bool(state.get("research_mode")),
        default_mode=default_mode,
    )


def get_mode_capabilities(state: dict[str, Any], settings) -> dict[str, bool]:
    """Return normalized mode capability switches used by agent nodes."""
    mode = get_agent_mode_from_state(state, default_mode=getattr(settings, "agent_default_mode", "pipeline"))
    deep_modes = {
        "research",
        "root_cause",
        "fix_plan",
        "knowledge_gap",
        "incident_commander",
        "onboarding_tutor",
    }
    planner_modes = {"research", "root_cause", "incident_commander", "onboarding_tutor"}

    planner_enabled = bool(getattr(settings, "rag_planner_enabled", False) and mode in planner_modes)
    tools_enabled = bool(getattr(settings, "rag_agent_tools_enabled", False) or mode in deep_modes)
    grade_enabled = bool(getattr(settings, "rag_grade_evidence_enabled", False) or mode in deep_modes or mode == "policy_compliance")
    llm_grade_enabled = bool(getattr(settings, "rag_llm_grade_enabled", False) or mode in deep_modes or mode == "policy_compliance")
    verify_enabled = bool(getattr(settings, "rag_verify_enabled", False) or mode in deep_modes or mode == "policy_compliance")
    strict_policy = bool(mode == "policy_compliance" and getattr(settings, "policy_mode_strict", True))

    return {
        "planner_enabled": planner_enabled,
        "tools_enabled": tools_enabled,
        "grade_enabled": grade_enabled,
        "llm_grade_enabled": llm_grade_enabled,
        "verify_enabled": verify_enabled,
        "strict_policy": strict_policy,
        "triage_mode": mode == "triage",
    }
