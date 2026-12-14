"""OpenAI-compatible chat completions API backed by Contexto RAG."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import get_graph
from app.api.chat import (
    _build_invoke_input,
    _gatekeeper_precheck,
    _stream_chat_response,
    _stream_clarify_response,
)
from app.api.deps import get_db
from app.api.deps_chat_auth import get_chat_principal
from app.models.db import Tenant
from app.models.schemas import ChatRequest
from app.security.guardrails import redact_pii
from app.security.tenant import resolve_tenant_project

router = APIRouter(tags=["openai-compat"])


class OpenAIChatMessage(BaseModel):
    role: str
    content: str | list[Any] = ""


class OpenAIChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[OpenAIChatMessage] = Field(min_length=1)
    stream: bool = False
    temperature: float | None = None
    agent_mode: Literal[
        "pipeline",
        "research",
        "triage",
        "root_cause",
        "fix_plan",
        "knowledge_gap",
        "policy_compliance",
        "incident_commander",
        "onboarding_tutor",
    ] | None = None


def _extract_user_message(messages: list[OpenAIChatMessage]) -> str:
    for msg in reversed(messages):
        if msg.role == "user":
            if isinstance(msg.content, str):
                return msg.content.strip()
            if isinstance(msg.content, list):
                parts = []
                for part in msg.content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        parts.append(str(part.get("text", "")))
                return " ".join(parts).strip()
    raise HTTPException(status_code=400, detail="No user message in messages")


def _openai_chunk(content: str | None, completion_id: str, *, finish: bool = False) -> str:
    delta: dict[str, Any] = {}
    if content is not None:
        delta["content"] = content
    choice: dict[str, Any] = {
        "index": 0,
        "delta": delta,
        "finish_reason": "stop" if finish else None,
    }
    payload = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "choices": [choice],
    }
    return f"data: {json.dumps(payload)}\n\n"


async def _adapt_contexto_sse_to_openai(
    source: AsyncGenerator[bytes, None],
    completion_id: str,
) -> AsyncGenerator[bytes, None]:
    citations: list[dict] = []
    buffer = b""
    async for chunk in source:
        buffer += chunk
        while b"\n\n" in buffer:
            part, buffer = buffer.split(b"\n\n", 1)
            line = part.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            etype = event.get("type")
            payload = event.get("payload") or {}
            if etype == "token":
                text = payload.get("text", "")
                if text:
                    yield _openai_chunk(text, completion_id).encode("utf-8")
            elif etype == "citation":
                citations.append(payload)
            elif etype == "error":
                raise HTTPException(
                    status_code=500,
                    detail=payload.get("message", "Stream failed"),
                )
            elif etype == "done":
                yield _openai_chunk(None, completion_id, finish=True).encode("utf-8")
                yield b"data: [DONE]\n\n"
    if citations:
        meta = json.dumps({"contexto_citations": citations})
        yield f": contexto-meta {meta}\n\n".encode("utf-8")


@router.post("/v1/chat/completions", response_model=None)
async def chat_completions(
    body: OpenAIChatCompletionRequest,
    request: Request,
    principal: dict = Depends(get_chat_principal),
    db: Session = Depends(get_db),
    x_contexto_tenant_id: int | None = Header(default=None, alias="X-Contexto-Tenant-Id"),
    x_contexto_project_id: int | None = Header(default=None, alias="X-Contexto-Project-Id"),
):
    tenant_id, project_id = resolve_tenant_project(
        principal, x_contexto_tenant_id, x_contexto_project_id
    )

    from app.config import get_settings  # noqa: PLC0415
    from app.security.rate_limit import check_tenant_rate_limit  # noqa: PLC0415

    settings = get_settings()
    check_tenant_rate_limit(
        tenant_id=tenant_id,
        limit=settings.rate_limit_chat_per_minute,
        window_seconds=60,
        enabled=settings.rate_limit_enabled,
    )

    user_message = _extract_user_message(body.messages)
    model_id = body.model

    chat_payload = ChatRequest(
        message=user_message,
        tenant_id=tenant_id,
        project_id=project_id,
        model_id=model_id,
        agent_mode=body.agent_mode,
    )

    processed_attachments: list[dict] = []
    pre_state = _gatekeeper_precheck(chat_payload, [], processed_attachments)
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"

    if pre_state.get("needs_clarification"):
        clarification = pre_state.get("clarification") or "Can you clarify your question?"
        source = _stream_clarify_response(
            clarification, db, chat_payload, principal, None
        )
    else:
        agent = get_graph()
        invoke_input = _build_invoke_input(chat_payload, [], processed_attachments)
        other_tenant_names = list(
            db.scalars(select(Tenant.name).where(~Tenant.id.in_(principal["tenant_ids"]))).all()
        )
        source = _stream_chat_response(
            agent=agent,
            invoke_input=invoke_input,
            tenant_names=other_tenant_names,
            db=db,
            payload=chat_payload,
            current_user=principal,
            attachments_json_str=None,
            request=request,
        )

    if body.stream:
        return StreamingResponse(
            _adapt_contexto_sse_to_openai(source, completion_id),
            media_type="text/event-stream",
            headers={"X-Contexto-Completion-Id": completion_id},
        )

    # Non-streaming: collect full answer from internal SSE
    answer_parts: list[str] = []
    citations: list[dict] = []
    async for chunk in source:
        text = chunk.decode("utf-8", errors="ignore")
        for line in text.split("\n"):
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "token":
                answer_parts.append(event.get("payload", {}).get("text", ""))
            elif event.get("type") == "citation":
                citations.append(event.get("payload", {}))

    answer = redact_pii("".join(answer_parts))
    return {
        "id": completion_id,
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }
        ],
        "contexto_citations": citations,
    }
