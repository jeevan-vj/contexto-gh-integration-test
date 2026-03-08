import json
import re

from app.agents.state import AgentState
from app.config import Settings, get_settings
from app.llm import get_chat_llm
from app.logging import get_logger


logger = get_logger(__name__)

INSUFFICIENT_EVIDENCE_RESPONSE = (
    "I don't have enough information in the knowledge base to answer this question. "
    "Please try rephrasing your question or contact support for further assistance."
)


def _clean_answer_text(text: str) -> str:
    """Remove internal/meta lines when model drifts from expected JSON answer style."""
    if not text:
        return ""

    blocked_prefixes = [
        "citation ids:",
        "citation id:",
        "confidence:",
        "has sufficient evidence:",
        "clarification question:",
        "here's my attempt at answering your question",
        "here is my attempt at answering your question",
    ]

    cleaned_lines: list[str] = []
    for line in text.splitlines():
        normalized = re.sub(r"[*`_#>\-\s]+", "", line.lower().strip())
        lower = line.lower().strip()
        if not lower:
            cleaned_lines.append(line)
            continue

        if (
            "has_sufficient_evidence" in lower
            or "citation_ids" in lower
            or "return only this json" in lower
            or ("set" in lower and "has_sufficient_evidence" in lower)
        ):
            continue
        if any(normalized.startswith(prefix.replace(" ", "")) for prefix in blocked_prefixes):
            continue
        cleaned_lines.append(line)

    # Remove duplicated adjacent lines and trim noisy trailing punctuation artifacts.
    deduped: list[str] = []
    for line in cleaned_lines:
        if deduped and deduped[-1].strip() == line.strip() and line.strip():
            continue
        deduped.append(line)

    text_out = "\n".join(deduped).strip()
    text_out = re.sub(r"\n{3,}", "\n\n", text_out)
    return text_out.strip()


def _extract_clarification_question(text: str) -> str | None:
    if not text:
        return None

    quoted = re.search(r"[\"“”]([^\"“”?]+\?)", text, re.IGNORECASE)
    if quoted:
        candidate = quoted.group(1).strip()
        if "attempt at answering" not in candidate.lower():
            return candidate

    line_match = re.search(r"(?:clarification question|follow-up question)\s*:\s*(.+?\?)", text, re.IGNORECASE | re.DOTALL)
    if line_match:
        candidate = line_match.group(1).strip().strip("\"'“”")
        if "attempt at answering" not in candidate.lower():
            return candidate

    return None


def _looks_like_insufficient_evidence(text: str) -> bool:
    lower = text.lower()
    return any(
        phrase in lower
        for phrase in [
            "no specific information",
            "not enough information",
            "insufficient evidence",
            "cannot determine from the provided evidence",
            "don't have enough information",
        ]
    )


def _clean_clarification_question(question: str | None) -> str | None:
    if not question:
        return None
    q = question.strip().strip("\"'` ")
    q = re.sub(r"\s+", " ", q)
    lower = q.lower()
    if "attempt at answering" in lower or "citation" in lower or "confidence" in lower:
        return None
    if "has sufficient evidence" in lower or "has_sufficient_evidence" in lower:
        return None
    if not q.endswith("?"):
        return None
    if len(q) < 12:
        return None
    return q


def _collect_component_file_candidates(evidence: list[dict], limit: int = 6) -> tuple[list[str], list[str]]:
    """Collect likely UI component file paths from source_code evidence."""
    file_paths: list[str] = []
    citation_ids: list[str] = []
    seen: set[str] = set()

    for item in evidence:
        if item.get("source_type") != "source_code":
            continue
        file_path = str(item.get("file_path") or "").strip()
        if not file_path:
            continue
        path_lower = file_path.lower()
        if not any(token in path_lower for token in ["/components/", ".tsx", ".jsx", "home", "index."]):
            continue
        if file_path in seen:
            continue
        seen.add(file_path)
        file_paths.append(file_path)
        citation_ids.append(str(item.get("id", "")))
        if len(file_paths) >= limit:
            break

    return file_paths, citation_ids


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
    for msg in chat_history[-6:]:
        role = "User" if msg.get("role") == "user" else "Assistant"
        formatted.append(f"{role}: {msg.get('content', '')[:500]}")

    return "\n".join(formatted)


def _build_evidence_with_ids(chunks: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Build evidence list with IDs and a lookup map for citation validation."""
    evidence = []
    chunk_lookup: dict[str, dict] = {}

    for item in chunks:
        chunk_id = item.get("id", "")
        payload = item.get("payload", {})
        source_type = payload.get("source_type", "document")

        if source_type == "resolved_chat":
            evidence_label = "previous_resolution"
        elif source_type == "source_code":
            evidence_label = "source_code"
        elif source_type == "github_issue":
            evidence_label = "github_issue"
        elif source_type == "github_pr":
            evidence_label = "github_pull_request"
        elif source_type == "github_wiki":
            evidence_label = "github_wiki"
        elif source_type == "github_discussion":
            evidence_label = "github_discussion"
        else:
            evidence_label = "knowledge_base"

        evidence_item: dict[str, object] = {
            "id": chunk_id,
            "source_name": payload.get("source_name", "unknown"),
            "source_type": source_type,
            "evidence_label": evidence_label,
            "snippet": (payload.get("chunk_text", "") or "")[:280],
            "source_url": payload.get("source_url"),
            "page": payload.get("page"),
            "start_time": payload.get("video_start_time"),
            "end_time": payload.get("video_end_time"),
        }

        if source_type == "source_code":
            meta = payload.get("metadata", {})
            evidence_item["file_path"] = payload.get("file_path") or meta.get("file_path")
            evidence_item["start_line"] = payload.get("start_line") or meta.get("start_line")
            evidence_item["end_line"] = payload.get("end_line") or meta.get("end_line")
            evidence_item["language"] = payload.get("language") or meta.get("language")
            evidence_item["repo"] = meta.get("repo")
            evidence_item["snippet"] = (payload.get("chunk_text", "") or "")[:500]

        if source_type.startswith("github_"):
            meta = payload.get("metadata", {})
            evidence_item["repo"] = meta.get("repo")
            evidence_item["issue_number"] = meta.get("issue_number")
            evidence_item["pr_number"] = meta.get("pr_number")
            evidence_item["state"] = meta.get("state")
            evidence_item["labels"] = meta.get("labels")
            evidence_item["author"] = meta.get("author")
            evidence_item["snippet"] = (payload.get("chunk_text", "") or "")[:500]

        evidence.append(evidence_item)
        chunk_lookup[chunk_id] = evidence_item

    return evidence, chunk_lookup


def _build_citations_from_ids(
    citation_ids: list[str],
    chunk_lookup: dict[str, dict],
    max_citations: int,
) -> list[dict]:
    """Map citation IDs to actual citation objects from retrieved chunks."""
    citations = []
    seen_ids: set[str] = set()

    for cid in citation_ids:
        if cid in seen_ids:
            continue
        if cid not in chunk_lookup:
            logger.warning("unknown_citation_id_rejected", citation_id=cid)
            continue

        seen_ids.add(cid)
        chunk = chunk_lookup[cid]
        citation: dict[str, object] = {
            "source_name": chunk["source_name"],
            "source_type": chunk["source_type"],
            "snippet": chunk["snippet"],
            "source_url": chunk.get("source_url"),
            "page": chunk.get("page"),
            "start_time": chunk.get("start_time"),
            "end_time": chunk.get("end_time"),
        }
        if chunk.get("source_type") == "source_code":
            citation["file_path"] = chunk.get("file_path")
            citation["start_line"] = chunk.get("start_line")
            citation["end_line"] = chunk.get("end_line")
            citation["language"] = chunk.get("language")
            citation["repo"] = chunk.get("repo")

        if str(chunk.get("source_type", "")).startswith("github_"):
            citation["repo"] = chunk.get("repo")
            citation["issue_number"] = chunk.get("issue_number")
            citation["pr_number"] = chunk.get("pr_number")
            citation["state"] = chunk.get("state")
            citation["author"] = chunk.get("author")

        citations.append(citation)

        if len(citations) >= max_citations:
            break

    return citations


def _make_insufficient_evidence_response() -> dict:
    return {
        "answer": INSUFFICIENT_EVIDENCE_RESPONSE,
        "confidence": 0.0,
        "citations": [],
        "used_general_knowledge": False,
    }


def _build_attachment_section(attachments: list[dict]) -> str:
    """Build an ATTACHED FILES section for text-based attachments."""
    if not attachments:
        return ""

    text_parts = []
    for att in attachments:
        filename = att.get("filename", "unknown")
        if att.get("is_image"):
            text_parts.append(f"- **{filename}** (image attached — see image content below)")
        elif att.get("text_content"):
            content = att["text_content"]
            text_parts.append(f"- **{filename}**:\n```\n{content}\n```")
        else:
            text_parts.append(f"- **{filename}** (binary file, contents not available)")

    return "\n\nATTACHED FILES (provided by the user for additional context):\n" + "\n".join(text_parts) + "\n"


def synthesis_node(state: AgentState) -> AgentState:
    settings = get_settings()
    llm = get_chat_llm(settings, temperature=0.1)

    chunks = state.get("retrieved_chunks", [])
    chat_history = state.get("chat_history", [])
    attachments = state.get("attachments", [])
    insufficient_evidence = state.get("insufficient_evidence", False)

    logger.info(
        "synthesis_started",
        retrieved_chunk_count=len(chunks),
        history_length=len(chat_history),
        attachment_count=len(attachments),
        insufficient_evidence=insufficient_evidence,
    )

    has_attachments = bool(attachments)

    if (insufficient_evidence or not chunks) and not has_attachments:
        logger.info("synthesis_insufficient_evidence")
        state["final_answer"] = _make_insufficient_evidence_response()
        return state

    evidence, chunk_lookup = _build_evidence_with_ids(chunks)

    history_section = ""
    if chat_history:
        formatted_history = _format_chat_history(chat_history)
        history_section = f"""
CONVERSATION HISTORY (for context - the user may be asking a follow-up question):
{formatted_history}

"""

    grounding_instruction = ""
    if not settings.rag_allow_general_knowledge:
        if has_attachments:
            grounding_instruction = """
CRITICAL GROUNDING RULE:
- You MUST ONLY use information from the provided evidence AND the attached files
- Attached files count as valid evidence — treat them the same as knowledge base evidence
- If the evidence and attachments together do not contain enough information, set "has_sufficient_evidence" to false
- Do NOT add any information from your general knowledge
"""
        else:
            grounding_instruction = """
CRITICAL GROUNDING RULE:
- You MUST ONLY use information from the provided evidence
- If the evidence does not contain enough information to answer, set "has_sufficient_evidence" to false
- Do NOT add any information from your general knowledge
"""

    attachment_section = _build_attachment_section(attachments)

    attachment_instruction = ""
    if has_attachments:
        attachment_instruction = """
ATTACHMENT HANDLING:
- The user has attached files for additional context — these are VALID EVIDENCE
- Analyze the attached content (text, images, code) to directly answer the user's question
- You MUST set "has_sufficient_evidence" to true if the attachments contain relevant information
- Attached files are sufficient on their own — you do NOT need KB evidence when attachments answer the question
- For images: describe what you see and answer the user's question about the image
"""

    prompt = f"""You are a technical support assistant. Answer the user's question using ONLY the knowledge base evidence provided.
{history_section}CURRENT QUESTION: {state['message']}

EVIDENCE FROM KNOWLEDGE BASE (each has an "id" field):
{json.dumps(evidence, indent=2)}
{attachment_section}{grounding_instruction}{attachment_instruction}
INSTRUCTIONS:
- If this appears to be a follow-up question, use the conversation history to understand what the user is referring to
- Resolve pronouns like "it", "they", "the data", "that" using context from previous messages
- If the user asks to "list" or "show more" about something discussed earlier, provide that information
- Reference evidence by returning the "id" values in the "citation_ids" array
- If the question is ambiguous or could mean multiple things, set "clarification_question" to a smart follow-up question that helps narrow it down. Examples:
  - "components" could mean React components, system components, or npm packages — ask which
  - "issues" could mean GitHub issues, known bugs, or open problems — ask which
  - "what's in the repo" is vague — ask if they want the tech stack, file structure, README summary, or open issues
- You can BOTH answer what you know AND ask for clarification in the same response
- Never mention internal fields like has_sufficient_evidence, citation_ids, or JSON instructions in the user-facing answer text

ANSWER FORMATTING:
- Use bullet points (•) when listing multiple items
- Put each issue/point on its own line using \\n
- Include issue codes (e.g., PG-001, OMS-002) at the start when available
- Use **bold** for section headings
- Prefix KB-sourced content with [KB]
- Prefix past resolved-ticket memory with [Previous Resolution]

SOURCE CODE REFERENCES:
- When evidence includes source_code items, reference the exact file_path and line range
- If you identify a bug or improvement, show a "SUGGESTED FIX" with the corrected code
- Format code locations as: **File:** `<file_path>` (lines <start_line>-<end_line>)
- Include a brief before/after showing what to change

GITHUB REFERENCES:
- When evidence includes github_issue, github_pr, github_wiki, or github_discussion items, include the repo name and item number
- Format issues as: [GitHub Issue] repo#number: description
- Format PRs as: [GitHub PR] repo#number: description (state: open/merged/closed)
- Format wiki pages as: [GitHub Wiki] repo/wiki/page-name
- Include the source_url as a direct GitHub link when referencing specific items
- For source_code from GitHub repos, include the repo name and file path
- When listing technologies or dependencies, extract them from package.json, requirements.txt, Cargo.toml, etc.

OUTPUT FORMAT - Return ONLY this JSON object, nothing else:
{{"answer": "your formatted answer here with \\n for newlines", "confidence": 0.9, "citation_ids": ["chunk-id-1", "chunk-id-2"], "has_sufficient_evidence": true, "clarification_question": null}}

Note: Set "clarification_question" to a helpful follow-up question string when the query is ambiguous, or null when no clarification is needed. You can still provide a partial answer in "answer" alongside the clarification."""

    image_attachments = [a for a in attachments if a.get("is_image") and a.get("base64_data")]
    if image_attachments and settings.llm_provider == "openai":
        message_content: list[dict] = [{"type": "text", "text": prompt}]
        for img in image_attachments:
            ct = img.get("content_type", "image/png")
            message_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{ct};base64,{img['base64_data']}"},
            })
        from langchain_core.messages import HumanMessage
        response = llm.invoke([HumanMessage(content=message_content)])
    else:
        response = llm.invoke(prompt)
    content = response.content if isinstance(response.content, str) else str(response.content)

    try:
        parsed = _extract_json(content)
        if isinstance(parsed, dict):
            parsed["answer"] = _clean_answer_text(str(parsed.get("answer", "")))
            if not parsed.get("clarification_question"):
                parsed["clarification_question"] = _extract_clarification_question(str(content))
        logger.info(
            "synthesis_llm_response",
            citation_id_count=len(parsed.get("citation_ids", [])) if isinstance(parsed, dict) else 0,
            confidence=parsed.get("confidence") if isinstance(parsed, dict) else None,
            has_sufficient_evidence=parsed.get("has_sufficient_evidence", True),
        )
    except (json.JSONDecodeError, AttributeError) as e:
        logger.warning("synthesis_json_parse_failed", error=str(e), content_preview=content[:200])
        raw_text = content.strip()
        cleaned_text = _clean_answer_text(raw_text)
        clarification_q = _extract_clarification_question(raw_text)
        looks_insufficient = _looks_like_insufficient_evidence(raw_text)

        component_files, component_citation_ids = _collect_component_file_candidates(evidence)
        if looks_insufficient:
            answer_parts: list[str] = []
            if cleaned_text:
                answer_parts.append(cleaned_text)
            if component_files:
                answer_parts.append(
                    "**Closest match from repo evidence:**\n"
                    + "\n".join(f"• `{path}`" for path in component_files)
                )
            parsed = {
                "answer": "\n\n".join(part for part in answer_parts if part).strip() or INSUFFICIENT_EVIDENCE_RESPONSE,
                "confidence": 0.45 if component_files else 0.2,
                "citation_ids": component_citation_ids or [c["id"] for c in evidence[:settings.rag_max_citations]],
                "has_sufficient_evidence": bool(component_files),
                "clarification_question": clarification_q,
            }
        else:
            has_real_answer = len(cleaned_text) > 50 and not cleaned_text.lower().startswith("i don't")
            if has_real_answer:
                logger.info("synthesis_using_raw_llm_output", length=len(cleaned_text))
                parsed = {
                    "answer": cleaned_text,
                    "confidence": 0.6,
                    "citation_ids": [c["id"] for c in evidence[:settings.rag_max_citations]],
                    "has_sufficient_evidence": True,
                    "clarification_question": clarification_q,
                }
            else:
                parsed = {
                    "answer": INSUFFICIENT_EVIDENCE_RESPONSE,
                    "confidence": 0.0,
                    "citation_ids": [],
                    "has_sufficient_evidence": False,
                    "clarification_question": clarification_q,
                }

    clarification_q = _clean_clarification_question(parsed.get("clarification_question"))

    has_sufficient = parsed.get("has_sufficient_evidence", True)
    if not has_sufficient and settings.rag_require_citation_for_claims and not has_attachments:
        logger.info("synthesis_llm_reported_insufficient_evidence", has_clarification=bool(clarification_q))
        if clarification_q:
            answer_text = _clean_answer_text(str(parsed.get("answer", "")))
            if answer_text:
                answer_text += f"\n\n**Need more details?** {clarification_q}"
            else:
                answer_text = clarification_q
            state["final_answer"] = {
                "answer": answer_text,
                "confidence": parsed.get("confidence", 0.3),
                "citations": [],
                "used_general_knowledge": False,
            }
        else:
            state["final_answer"] = _make_insufficient_evidence_response()
        return state

    citation_ids = parsed.get("citation_ids", [])
    if not isinstance(citation_ids, list):
        citation_ids = []

    citations = _build_citations_from_ids(
        citation_ids,
        chunk_lookup,
        settings.rag_max_citations,
    )

    if settings.rag_require_citation_for_claims and not citations and chunks:
        logger.warning("synthesis_no_valid_citations_fallback")
        citations = _build_citations_from_ids(
            [c["id"] for c in evidence[:settings.rag_max_citations]],
            chunk_lookup,
            settings.rag_max_citations,
        )

    answer_text = parsed.get("answer", INSUFFICIENT_EVIDENCE_RESPONSE)
    answer_text = _clean_answer_text(str(answer_text))
    if clarification_q and answer_text:
        answer_text += f"\n\n**Would you like more detail?** {clarification_q}"

    final_answer = {
        "answer": answer_text,
        "confidence": parsed.get("confidence", 0.5),
        "citations": citations,
        "used_general_knowledge": False,
    }

    logger.info(
        "synthesis_complete",
        citation_count=len(citations),
        confidence=final_answer["confidence"],
    )

    state["final_answer"] = final_answer
    return state
