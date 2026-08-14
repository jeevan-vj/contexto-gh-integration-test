from app.agents.state import AgentState
from app.logging import get_logger


logger = get_logger(__name__)


def gatekeeper_node(state: AgentState) -> AgentState:
    message = state["message"].strip()
    lower_msg = message.lower()
    chat_history = state.get("chat_history", [])
    logger.info("gatekeeper_check", message_length=len(message), has_history=len(chat_history) > 0)

    has_attachments = bool(state.get("attachments"))

    # Short messages are OK if there's conversation history (follow-up) or attachments
    is_short = len(message.split()) < 3
    has_context = len(chat_history) > 0 or has_attachments
    
    suppress_clarification = bool(state.get("suppress_clarification"))
    needs_clarification = ((is_short and not has_context) or "help" == lower_msg) and not suppress_clarification
    state["needs_clarification"] = needs_clarification

    # Generic / all_authorized chat intentionally searches across authorized workspaces.
    allow_cross_scope = state.get("scope_mode") == "all_authorized"
    if (
        not allow_cross_scope
        and ("other tenant" in lower_msg or "all customers" in lower_msg)
        and not suppress_clarification
    ):
        state["clarification"] = "Your query looks cross-tenant. Please ask within the selected tenant/project scope."
        state["needs_clarification"] = True
        logger.warning("gatekeeper_cross_tenant_detected")

    logger.info("gatekeeper_result", needs_clarification=state["needs_clarification"])
    return state
