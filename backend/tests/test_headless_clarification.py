from app.agents.gatekeeper import gatekeeper_node
from app.agents.mode_nodes import triage_node
from app.agents.state import AgentState


def test_gatekeeper_skips_clarification_when_suppressed():
    state: AgentState = {
        "message": "hi",
        "tenant_id": 1,
        "suppress_clarification": True,
    }
    result = gatekeeper_node(state)
    assert result["needs_clarification"] is False


def test_triage_skips_followups_when_suppressed():
    state: AgentState = {
        "message": "payment broken",
        "tenant_id": 1,
        "agent_mode": "triage",
        "suppress_clarification": True,
    }
    result = triage_node(state)
    assert result["needs_clarification"] is False
    assert result["mode_summary"]["suppress_clarification"] is True

