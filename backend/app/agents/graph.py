from langgraph.graph import END, START, StateGraph

from app.agents.gatekeeper import gatekeeper_node
from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState
from app.agents.synthesis import synthesis_node


def _route_after_gatekeeper(state: AgentState) -> str:
    return "clarify" if state.get("needs_clarification") else "retrieve"


def _clarify_node(state: AgentState) -> AgentState:
    state["final_answer"] = {
        "answer": state.get("clarification", "Can you clarify your question?"),
        "confidence": 1.0,
        "citations": [],
    }
    return state


def compile_graph():
    graph = StateGraph(AgentState)
    graph.add_node("gatekeeper", gatekeeper_node)
    graph.add_node("retrieve", retrieval_node)
    graph.add_node("synthesis", synthesis_node)
    graph.add_node("clarify", _clarify_node)

    graph.add_edge(START, "gatekeeper")
    graph.add_conditional_edges("gatekeeper", _route_after_gatekeeper, {"clarify": "clarify", "retrieve": "retrieve"})
    graph.add_edge("retrieve", "synthesis")
    graph.add_edge("clarify", END)
    graph.add_edge("synthesis", END)
    return graph.compile()
