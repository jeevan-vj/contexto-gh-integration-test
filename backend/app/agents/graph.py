import time

from langgraph.graph import END, START, StateGraph

from app.agents.gatekeeper import gatekeeper_node
from app.agents.rerank import rerank_node
from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState
from app.agents.synthesis import synthesis_node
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
        timings = dict(state.get("node_timings") or {})
        start = time.perf_counter()
        try:
            result = fn(state)
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            timings[name] = elapsed_ms
            result["node_timings"] = timings
            logger.info("node_completed", node=name, elapsed_ms=elapsed_ms)
            return result
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            timings[name] = elapsed_ms
            logger.error("node_failed", node=name, error=str(exc), elapsed_ms=elapsed_ms, exc_info=True)
            state["node_timings"] = timings
            state["error_node"] = name
            state["final_answer"] = dict(SAFE_ERROR_RESPONSE)
            state["needs_clarification"] = False
            return state

    return wrapper


def _route_after_gatekeeper(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "clarify" if state.get("needs_clarification") else "retrieve"


def _route_after_retrieve(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "rerank"


def _route_after_rerank(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "synthesis"


def _clarify_node(state: AgentState) -> AgentState:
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
    graph.add_node("retrieve", _safe_node("retrieve", retrieval_node))
    graph.add_node("rerank", _safe_node("rerank", rerank_node))
    graph.add_node("synthesis", _safe_node("synthesis", synthesis_node))
    graph.add_node("clarify", _clarify_node)
    graph.add_node("end_on_error", _noop_end)

    graph.add_edge(START, "gatekeeper")
    graph.add_conditional_edges(
        "gatekeeper",
        _route_after_gatekeeper,
        {"clarify": "clarify", "retrieve": "retrieve", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "retrieve",
        _route_after_retrieve,
        {"rerank": "rerank", "end_on_error": "end_on_error"},
    )
    graph.add_conditional_edges(
        "rerank",
        _route_after_rerank,
        {"synthesis": "synthesis", "end_on_error": "end_on_error"},
    )
    graph.add_edge("clarify", END)
    graph.add_edge("synthesis", END)
    graph.add_edge("end_on_error", END)
    return graph.compile()


_cached_graph = None


def get_graph():
    """Return a cached compiled graph singleton for production use."""
    global _cached_graph
    if _cached_graph is None:
        _cached_graph = compile_graph()
    return _cached_graph
