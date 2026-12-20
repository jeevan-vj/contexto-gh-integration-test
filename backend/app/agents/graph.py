import time

from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph

from app.agents.agent_tools import agent_tools_node, route_after_retrieve_with_tools
from app.agents.gatekeeper import gatekeeper_node
from app.agents.grade_evidence import grade_evidence_node, route_after_grade
from app.agents.mode_nodes import (
    fix_plan_node,
    incident_commander_node,
    knowledge_gap_node,
    mode_passthrough_node,
    mode_router_node,
    onboarding_tutor_node,
    policy_compliance_node,
    root_cause_node,
    route_after_mode_router,
    route_after_triage,
    triage_node,
)
from app.agents.modes import get_agent_mode_from_state
from app.agents.planner import planner_node, route_after_planner
from app.agents.rerank import rerank_node
from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState
from app.agents.stream_events import ChatCancelled, emit_status, get_stream_queue, raise_if_cancelled
from app.agents.synthesis import synthesis_node
from app.agents.verify import route_after_verify, verify_node
from app.agents.web_search import web_search_node
from app.llm.errors import classify_llm_error
from app.logging import get_logger

logger = get_logger(__name__)

SAFE_ERROR_RESPONSE = {
    "answer": "Something went wrong while processing your question. Please try again.",
    "confidence": 0.0,
    "citations": [],
    "used_general_knowledge": False,
}


def _safe_node(name: str, fn):
    """Wrap a node with an error boundary and per-node timing.

    Intentionally avoids functools.wraps — LangGraph's runnable internals
    follow __wrapped__ to unwrap decorated functions, which would bypass
    the error boundary.
    """

    def wrapper(state: AgentState) -> AgentState:
        config = get_config()
        raise_if_cancelled(config)
        timings = dict(state.get("node_timings") or {})
        start = time.perf_counter()
        emit_status(get_stream_queue(config), name)
        try:
            result = fn(state)
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            timings[name] = elapsed_ms
            result["node_timings"] = timings
            logger.info("node_completed", node=name, elapsed_ms=elapsed_ms)
            return result
        except ChatCancelled:
            logger.info("chat_run_cancelled", node=name, elapsed_ms=round((time.perf_counter() - start) * 1000, 1))
            raise
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            timings[name] = elapsed_ms
            logger.error("node_failed", node=name, error=str(exc), elapsed_ms=elapsed_ms, exc_info=True)
            state["node_timings"] = timings
            state["error_node"] = name
            state["error_detail"] = classify_llm_error(exc).as_dict()
            state["final_answer"] = dict(SAFE_ERROR_RESPONSE)
            state["needs_clarification"] = False
            return state

    return wrapper


def _route_after_gatekeeper(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    if state.get("needs_clarification"):
        return "clarify"
    if get_agent_mode_from_state(state) == "triage":
        return "triage"
    return "planner"




def _route_after_rerank(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "grade"


def _route_after_web_search(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "synthesis"


def _clarify_node(state: AgentState) -> AgentState:
    emit_status(get_stream_queue(get_config()), "clarify")
    state["final_answer"] = {
        "answer": state.get("clarification", "Can you clarify your question?"),
        "confidence": 1.0,
        "citations": [],
    }
    return state


def _noop_end(state: AgentState) -> AgentState:
    """Terminal node for error paths that already set final_answer."""
    return state


def compile_graph():
    graph = StateGraph(AgentState)
    graph.add_node("gatekeeper", _safe_node("gatekeeper", gatekeeper_node))
    graph.add_node("triage", _safe_node("triage", triage_node))
    graph.add_node("planner", _safe_node("planner", planner_node))
    graph.add_node("retrieve", _safe_node("retrieve", retrieval_node))
    graph.add_node("agent_tools", _safe_node("agent_tools", agent_tools_node))
    graph.add_node("rerank", _safe_node("rerank", rerank_node))
    graph.add_node("grade", _safe_node("grade", grade_evidence_node))
    graph.add_node("web_search", _safe_node("web_search", web_search_node))
    graph.add_node("synthesis", _safe_node("synthesis", synthesis_node))
    graph.add_node("verify", _safe_node("verify", verify_node))
    graph.add_node("mode_router", _safe_node("mode_router", mode_router_node))
    graph.add_node("mode_passthrough", _safe_node("mode_passthrough", mode_passthrough_node))
    graph.add_node("root_cause", _safe_node("root_cause", root_cause_node))
    graph.add_node("fix_plan", _safe_node("fix_plan", fix_plan_node))
    graph.add_node("knowledge_gap", _safe_node("knowledge_gap", knowledge_gap_node))
    graph.add_node("policy_compliance", _safe_node("policy_compliance", policy_compliance_node))
    graph.add_node("incident_commander", _safe_node("incident_commander", incident_commander_node))
    graph.add_node("onboarding_tutor", _safe_node("onboarding_tutor", onboarding_tutor_node))
    graph.add_node("clarify", _clarify_node)
    graph.add_node("end_on_error", _noop_end)

    graph.add_edge(START, "gatekeeper")
    graph.add_conditional_edges(
        "gatekeeper",
        _route_after_gatekeeper,
        {
            "clarify": "clarify",
            "triage": "triage",
            "planner": "planner",
            "end_on_error": "end_on_error",
        },
    )
    graph.add_conditional_edges(
        "triage",
        route_after_triage,
        {"clarify": "clarify", "planner": "planner", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {"retrieve": "retrieve", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "retrieve",
        route_after_retrieve_with_tools,
        {"agent_tools": "agent_tools", "end_on_error": "end_on_error"},
    )
    graph.add_edge("agent_tools", "rerank")
    graph.add_conditional_edges(
        "rerank",
        _route_after_rerank,
        {"grade": "grade", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "grade",
        route_after_grade,
        {
            "retrieve": "retrieve",
            "web_search": "web_search",
            "synthesis": "synthesis",
            "end_on_error": "end_on_error",
        },
    )
    graph.add_conditional_edges(
        "web_search",
        _route_after_web_search,
        {"synthesis": "synthesis", "end_on_error": "end_on_error"},
    )
    graph.add_edge("clarify", END)
    graph.add_conditional_edges(
        "verify",
        route_after_verify,
        {"retrieve": "retrieve", "end": "mode_router", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "mode_router",
        route_after_mode_router,
        {
            "mode_passthrough": "mode_passthrough",
            "root_cause": "root_cause",
            "fix_plan": "fix_plan",
            "knowledge_gap": "knowledge_gap",
            "policy_compliance": "policy_compliance",
            "incident_commander": "incident_commander",
            "onboarding_tutor": "onboarding_tutor",
            "end_on_error": "end_on_error",
        },
    )
    graph.add_edge("synthesis", "verify")
    graph.add_edge("mode_passthrough", END)
    graph.add_edge("root_cause", END)
    graph.add_edge("fix_plan", END)
    graph.add_edge("knowledge_gap", END)
    graph.add_edge("policy_compliance", END)
    graph.add_edge("incident_commander", END)
    graph.add_edge("onboarding_tutor", END)
    graph.add_edge("end_on_error", END)
    return graph.compile()


_cached_graph = None


def get_graph():
    """Return a cached compiled graph singleton for production use."""
    global _cached_graph
    if _cached_graph is None:
        _cached_graph = compile_graph()
    return _cached_graph
