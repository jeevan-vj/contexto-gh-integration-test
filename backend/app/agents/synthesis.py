import json
import re

from app.agents.state import AgentState
from app.config import get_settings
from app.llm import get_chat_llm
from app.logging import get_logger


logger = get_logger(__name__)


def _extract_json(text: str) -> dict:
    """Extract JSON from LLM response, handling markdown code blocks."""
    json_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if json_match:
        text = json_match.group(1).strip()
    
    brace_match = re.search(r"\{[\s\S]*\}", text)
    if brace_match:
        text = brace_match.group(0)
    
    return json.loads(text)


def synthesis_node(state: AgentState) -> AgentState:
    settings = get_settings()
    llm = get_chat_llm(settings, temperature=0.1)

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
                "source_url": payload.get("source_url"),
                "page": payload.get("page"),
                "start_time": payload.get("video_start_time"),
                "end_time": payload.get("video_end_time"),
            }
        )

    prompt = (
        "You are a support knowledge synthesis agent.\n"
        "Based on the evidence provided, answer the user's question.\n"
        "Respond with ONLY valid JSON (no markdown, no explanation), with these keys:\n"
        '- "answer": string with your helpful response\n'
        '- "confidence": number 0-1 indicating confidence\n'
        '- "citations": array of objects with source_name, source_url, snippet from the evidence used\n\n'
        f"Question: {state['message']}\n\n"
        f"Evidence: {json.dumps(evidence)}"
    )
    response = llm.invoke(prompt)
    content = response.content if isinstance(response.content, str) else str(response.content)

    try:
        parsed = _extract_json(content)
        logger.info(
            "synthesis_complete",
            citation_count=len(parsed.get("citations", [])) if isinstance(parsed, dict) else 0,
            confidence=parsed.get("confidence") if isinstance(parsed, dict) else None,
        )
    except (json.JSONDecodeError, AttributeError):
        parsed = {"answer": content, "confidence": 0.5, "citations": evidence[:3]}
        logger.warning("synthesis_fallback_non_json", fallback_citation_count=len(parsed["citations"]))

    state["final_answer"] = parsed
    return state
