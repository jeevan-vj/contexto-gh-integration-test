from app.agents.state import AgentState
from app.logging import get_logger


logger = get_logger(__name__)


def gatekeeper_node(state: AgentState) -> AgentState:
    message = state["message"].strip()
    lower_msg = message.lower()
    logger.info("gatekeeper_check", message_length=len(message))

    needs_clarification = len(message.split()) < 3 or "help" == lower_msg
    state["needs_clarification"] = needs_clarification

    if "other tenant" in lower_msg or "all customers" in lower_msg:
        state["clarification"] = "Your query looks cross-tenant. Please ask within the selected tenant/project scope."
        state["needs_clarification"] = True
        logger.warning("gatekeeper_cross_tenant_detected")

    logger.info("gatekeeper_result", needs_clarification=state["needs_clarification"])
    return state
