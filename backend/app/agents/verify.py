"""Post-synthesis groundedness verification (VA1)."""

from __future__ import annotations

import json
import re

from langgraph.config import get_config

from app.agents.modes import get_agent_mode_from_state, get_mode_capabilities
from app.agents.state import AgentState
from app.agents.stream_events import emit_agent_step, get_stream_queue
from app.config import get_settings
from app.llm.factory import get_chat_llm_for_request
from app.logging import get_logger

logger = get_logger(__name__)


def _verify_enabled(state: AgentState, settings) -> bool:
    return get_mode_capabilities(state, settings)["verify_enabled"]


def _extract_json(text: str) -> dict:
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


def _build_verify_prompt(answer: str, citations: list[dict]) -> str:
    compact_citations = [
        {
            "source_name": c.get("source_name"),
            "snippet": str(c.get("snippet", ""))[:900],
        }
        for c in citations[:8]
    ]
    return f"""Evaluate if each factual claim in ANSWER is supported by CITATIONS.
Return ONLY JSON:
{{"faithfulness": 0.0, "supported": [], "unsupported": []}}

ANSWER:
{answer}

CITATIONS:
{json.dumps(compact_citations, indent=2)}

Rules:
- faithfulness is between 0 and 1.
- "supported" lists short supported claims.
- "unsupported" lists short claims not grounded in citations.
"""


def _append_agent_step(state: AgentState, step: str, detail: str, data: dict | None = None) -> None:
    steps = list(state.get("agent_steps") or [])
    steps.append(
        {
            "step": step,
            "detail": detail,
            "data": data,
            "mode": get_agent_mode_from_state(state),
            "step_kind": "verification",
        }
    )
    state["agent_steps"] = steps


def _claim_text(claim: object) -> str:
    if isinstance(claim, str):
        return claim.strip()
    if isinstance(claim, dict):
        for key in ("claim", "text", "statement"):
            value = claim.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return json.dumps(claim, sort_keys=True)
    return str(claim).strip()


def _build_retry_query(state: AgentState, unsupported_claims: list[str]) -> str | None:
    if not unsupported_claims:
        return None
    claims = "; ".join(text for claim in unsupported_claims[:2] if (text := _claim_text(claim)))
    if not claims:
        return None
    return f"{state.get('message', '')} {claims}".strip()


_REFUSAL_MARKERS = (
    "don't have enough information",
    "do not have enough information",
    "not enough information in the knowledge base",
    "contact support for further assistance",
)


def _is_refusal_claim(claim: str) -> bool:
    lowered = claim.lower()
    return any(marker in lowered for marker in _REFUSAL_MARKERS)


def _strip_unsupported_claims(answer: str, unsupported_claims: list[str]) -> str:
    if not answer.strip() or not unsupported_claims:
        return answer

    claims = [text for claim in unsupported_claims if (text := _claim_text(claim)) and not _is_refusal_claim(text)]
    if not claims:
        return answer

    answer_lines = [line for line in answer.splitlines() if line.strip()]
    kept_lines: list[str] = []
    removed = 0
    lowered_claims = [claim.lower() for claim in claims]
    for line in answer_lines:
        line_lower = line.lower()
        if any(claim in line_lower for claim in lowered_claims):
            removed += 1
            continue
        kept_lines.append(line)

    if removed == 0 or kept_lines:
        return "\n".join(kept_lines or answer_lines).strip()
    return f"[Unsupported claim removed: {claims[0]}]"


def _call_verify_llm(state: AgentState, settings) -> dict:
    final_answer = state.get("final_answer") or {}
    llm = get_chat_llm_for_request(state.get("model_id"), settings, temperature=0)
    response = llm.invoke(
        _build_verify_prompt(
            str(final_answer.get("answer", "")),
            final_answer.get("citations", []),
        )
    )
    content = response.content if hasattr(response, "content") else str(response)
    raw = _extract_json(content)
    if not isinstance(raw, dict):
        raise ValueError("verify output must be a json object")
    faithfulness = raw.get("faithfulness")
    try:
        faithfulness = float(faithfulness)
    except (TypeError, ValueError):
        faithfulness = 1.0
    return {
        "faithfulness": max(0.0, min(1.0, faithfulness)),
        "supported_claims": raw.get("supported") if isinstance(raw.get("supported"), list) else [],
        "unsupported_claims": [
            text
            for item in (raw.get("unsupported") if isinstance(raw.get("unsupported"), list) else [])
            if (text := _claim_text(item))
        ],
    }


def verify_node(state: AgentState) -> AgentState:
    settings = get_settings()
    try:
        stream_queue = get_stream_queue(get_config())
    except Exception:
        stream_queue = None

    final_answer = state.get("final_answer") or {}
    if not _verify_enabled(state, settings):
        verification = {
            "enabled": False,
            "faithfulness": 1.0,
            "supported_claims": [],
            "unsupported_claims": [],
            "verdict": "not_enabled",
        }
        state["verification"] = verification
        state["verification_needs_retry"] = False
        final_answer["verification"] = verification
        state["final_answer"] = final_answer
        return state

    verify_pass = state.get("verify_pass", 0)
    faithfulness = 1.0
    supported_claims: list[str] = []
    unsupported_claims: list[str] = []
    try:
        parsed = _call_verify_llm(state, settings)
        faithfulness = parsed["faithfulness"]
        supported_claims = parsed["supported_claims"]
        unsupported_claims = parsed["unsupported_claims"]
    except Exception as exc:
        logger.warning("verify_llm_failed", error=str(exc))

    threshold = settings.rag_verify_faithfulness_threshold
    max_passes = settings.rag_max_verify_passes
    unfaithful = faithfulness < threshold or bool(unsupported_claims)
    should_retry = bool(unfaithful and verify_pass < max_passes)

    verdict = "grounded"
    if unsupported_claims and not should_retry:
        verdict = "partially_grounded"
    elif unfaithful and should_retry:
        verdict = "needs_retry"
    elif faithfulness < threshold:
        verdict = "ungrounded"

    verification = {
        "enabled": True,
        "faithfulness": faithfulness,
        "supported_claims": supported_claims,
        "unsupported_claims": unsupported_claims,
        "verdict": verdict,
    }
    state["verification"] = verification
    state["verification_needs_retry"] = should_retry

    if should_retry:
        state["verify_pass"] = verify_pass + 1
        state["force_query_expansion"] = True
        rewritten_query = _build_retry_query(state, unsupported_claims)
        if rewritten_query:
            state["rewritten_query"] = rewritten_query
        detail = "Verification failed; retrieving stronger evidence"
        data = {
            "faithfulness": faithfulness,
            "verify_pass": state["verify_pass"],
            "unsupported_claim_count": len(unsupported_claims),
        }
        _append_agent_step(state, "verify", detail, data)
        emit_agent_step(
            stream_queue,
            "verify",
            detail,
            data,
            mode=get_agent_mode_from_state(state),
            step_kind="verification",
        )
        return state

    if unsupported_claims:
        final_answer["answer"] = _strip_unsupported_claims(str(final_answer.get("answer", "")), unsupported_claims)
        existing_confidence = float(final_answer.get("confidence", 0.0) or 0.0)
        final_answer["confidence"] = max(0.1, round(existing_confidence * max(faithfulness, 0.1), 3))

    final_answer["verification"] = verification
    state["final_answer"] = final_answer
    detail = "Verification passed"
    if unsupported_claims:
        detail = "Removed unsupported claims from final answer"
    data = {
        "faithfulness": faithfulness,
        "unsupported_claim_count": len(unsupported_claims),
    }
    _append_agent_step(state, "verify", detail, data)
    emit_agent_step(
        stream_queue,
        "verify",
        detail,
        data,
        mode=get_agent_mode_from_state(state),
        step_kind="verification",
    )
    return state


def route_after_verify(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    if state.get("verification_needs_retry"):
        return "retrieve"
    return "end"
