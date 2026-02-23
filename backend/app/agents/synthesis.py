import json

from langchain_openai import ChatOpenAI

from app.agents.state import AgentState
from app.config import get_settings
from app.logging import get_logger


logger = get_logger(__name__)


def synthesis_node(state: AgentState) -> AgentState:
    settings = get_settings()
    llm = ChatOpenAI(model=settings.openai_chat_model, api_key=settings.openai_api_key, temperature=0.1)

    chunks = state.get("retrieved_chunks", [])
    logger.info("synthesis_started", retrieved_chunk_count=len(chunks))
    evidence = []
    for item in chunks:
        payload = item.get("payload", {})
        evidence.append(
            {
                "source_name": payload.get("source_name", "unknown"),
                "source_type": payload.get("source_type", "document"),
                "snippet": (payload.get("chunk_text", "") or "")[:280],
                "page": payload.get("page"),
                "start_time": payload.get("video_start_time"),
                "end_time": payload.get("video_end_time"),
            }
        )

    prompt = (
        "You are a support knowledge synthesis agent. "
        "Return strict JSON with keys answer, confidence, citations. "
        "Use citations only from given evidence. "
        f"Question: {state['message']}\n"
        f"Evidence: {json.dumps(evidence)}"
    )
    response = llm.invoke(prompt)
    content = response.content if isinstance(response.content, str) else str(response.content)

    try:
        parsed = json.loads(content)
        logger.info(
            "synthesis_complete",
            citation_count=len(parsed.get("citations", [])) if isinstance(parsed, dict) else 0,
            confidence=parsed.get("confidence") if isinstance(parsed, dict) else None,
        )
    except json.JSONDecodeError:
        parsed = {"answer": content, "confidence": 0.5, "citations": evidence[:3]}
        logger.warning("synthesis_fallback_non_json", fallback_citation_count=len(parsed["citations"]))

    state["final_answer"] = parsed
    return state
