import json
import re

from app.agents.state import AgentState
from app.config import get_settings
from app.llm import get_chat_llm
from app.logging import get_logger


logger = get_logger(__name__)


def _extract_json(text: str) -> dict:
    """Extract JSON from LLM response, handling markdown code blocks and preamble text."""
    json_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if json_match:
        text = json_match.group(1).strip()
    
    first_brace = text.find("{")
    if first_brace != -1:
        depth = 0
        for i, char in enumerate(text[first_brace:], start=first_brace):
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    text = text[first_brace : i + 1]
                    break
    
    return json.loads(text)


def _format_chat_history(chat_history: list[dict]) -> str:
    """Format chat history for inclusion in the prompt."""
    if not chat_history:
        return ""
    
    formatted = []
    for msg in chat_history[-6:]:  # Last 6 messages (3 exchanges) for context
        role = "User" if msg.get("role") == "user" else "Assistant"
        formatted.append(f"{role}: {msg.get('content', '')[:500]}")
    
    return "\n".join(formatted)


def synthesis_node(state: AgentState) -> AgentState:
    settings = get_settings()
    llm = get_chat_llm(settings, temperature=0.1)

    chunks = state.get("retrieved_chunks", [])
    chat_history = state.get("chat_history", [])
    logger.info("synthesis_started", retrieved_chunk_count=len(chunks), history_length=len(chat_history))
    evidence = []
    for item in chunks:
        payload = item.get("payload", {})
        source_type = payload.get("source_type", "document")
        evidence.append(
            {
                "source_name": payload.get("source_name", "unknown"),
                "source_type": source_type,
                "evidence_label": "previous_resolution" if source_type == "resolved_chat" else "knowledge_base",
                "snippet": (payload.get("chunk_text", "") or "")[:280],
                "source_url": payload.get("source_url"),
                "page": payload.get("page"),
                "start_time": payload.get("video_start_time"),
                "end_time": payload.get("video_end_time"),
            }
        )

    history_section = ""
    if chat_history:
        formatted_history = _format_chat_history(chat_history)
        history_section = f"""
CONVERSATION HISTORY (for context - the user may be asking a follow-up question):
{formatted_history}

"""

    prompt = f"""You are a technical support assistant. Answer the user's question using the knowledge base evidence.
{history_section}CURRENT QUESTION: {state['message']}

EVIDENCE FROM KNOWLEDGE BASE:
{json.dumps(evidence, indent=2)}

INSTRUCTIONS:
- If this appears to be a follow-up question, use the conversation history to understand what the user is referring to
- Resolve pronouns like "it", "they", "the data", "that" using context from previous messages
- If the user asks to "list" or "show more" about something discussed earlier, provide that information

ANSWER FORMATTING:
- Use bullet points (•) when listing multiple items
- Put each issue/point on its own line using \\n
- Include issue codes (e.g., PG-001, OMS-002) at the start when available
- Use **bold** for section headings
- Prefix KB-sourced content with [KB]
- Prefix past resolved-ticket memory with [Previous Resolution]
- If a past resolved ticket is used, clearly note it came from previous support history
- If adding general knowledge, prefix with [LLM] at the end

OUTPUT FORMAT - Return ONLY this JSON object, nothing else:
{{"answer": "your formatted answer here with \\n for newlines", "confidence": 0.9, "citations": [{{"source_name": "file.md", "source_url": "url", "snippet": "text"}}], "used_general_knowledge": false}}"""
    response = llm.invoke(prompt)
    content = response.content if isinstance(response.content, str) else str(response.content)

    try:
        parsed = _extract_json(content)
        logger.info(
            "synthesis_complete",
            citation_count=len(parsed.get("citations", [])) if isinstance(parsed, dict) else 0,
            confidence=parsed.get("confidence") if isinstance(parsed, dict) else None,
        )
    except (json.JSONDecodeError, AttributeError) as e:
        logger.warning("synthesis_json_parse_failed", error=str(e), content_preview=content[:200])
        answer_match = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)(?:"|$)', content, re.DOTALL)
        if answer_match:
            answer_text = answer_match.group(1)
            answer_text = answer_text.replace('\\"', '"').replace("\\n", "\n")
        else:
            answer_text = re.sub(r'^[^{]*', '', content)
            answer_text = re.sub(r'"confidence".*$', '', answer_text, flags=re.DOTALL)
            answer_text = re.sub(r'^.*?"answer"\s*:\s*"?', '', answer_text)
            answer_text = answer_text.strip().rstrip('",')
        
        parsed = {
            "answer": answer_text or "I found relevant information but had trouble formatting the response. Please try again.",
            "confidence": 0.5,
            "citations": evidence[:3],
            "used_general_knowledge": True,
        }
        logger.warning("synthesis_fallback_extracted", fallback_citation_count=len(parsed["citations"]))

    state["final_answer"] = parsed
    return state
