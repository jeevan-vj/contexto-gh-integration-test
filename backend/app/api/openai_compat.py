"""OpenAI-compatible chat completions API backed by Contexto RAG."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncGenerator
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import get_graph
from app.agents.stream_events import SSE_HEADERS
from app.api.chat import (
    _build_invoke_input,
    _gatekeeper_precheck,
    _stream_chat_response,
    _stream_clarify_response,
)
from app.api.deps import get_db
from app.api.deps_chat_auth import get_chat_principal
from app.chat_runs.runner import RequestStopSignal
from app.models.db import Tenant
from app.models.schemas import ChatRequest
from app.security.audit import audit_chat_query
from app.security.guardrails import redact_pii
from app.security.query_scope import resolve_query_scope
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


REVISED_SEPARATOR = "\n\n[Revised after verification]\n\n"
FINAL_ANSWER_CHUNK_CHARS = 40


def _chunk_answer(answer: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    for word in re.findall(r"\S+\s*|\s+", answer):
        current += word
        if len(current) >= FINAL_ANSWER_CHUNK_CHARS:
            chunks.append(current)
            current = ""
    if current:
        chunks.append(current)
    return chunks


def _openai_error_chunk(payload: dict) -> bytes:
    error = {
        "message": payload.get("message") or "Stream failed",
        "type": "contexto_error",
        "code": payload.get("code") or "STREAM_FAILED",
    }
    return f"data: {json.dumps({'error': error})}\n\n".encode("utf-8")


async def _iter_contexto_frames(source: AsyncGenerator[bytes, None]) -> AsyncGenerator[tuple[str, Any], None]:
    """Yield ("comment", raw_bytes) for SSE comments and ("event", dict) for data frames."""
    buffer = b""
    async for chunk in source:
        buffer += chunk
        while b"\n\n" in buffer:
            part, buffer = buffer.split(b"\n\n", 1)
            line = part.decode("utf-8", errors="ignore").strip()
            if line.startswith(":"):
                yield "comment", part + b"\n\n"
                continue
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            try:
                yield "event", json.loads(raw)
            except json.JSONDecodeError:
                continue


async def _adapt_contexto_sse_to_openai(
    source: AsyncGenerator[bytes, None],
    completion_id: str,
    mode: str = "final",
) -> AsyncGenerator[bytes, None]:
    citations: list[dict] = []
    async for kind, frame in _iter_contexto_frames(source):
        if kind == "comment":
            yield frame
            continue
        etype = frame.get("type")
        payload = frame.get("payload") or {}
        if etype == "token" and mode == "live":
            text = payload.get("text", "")
            if text:
                yield _openai_chunk(text, completion_id).encode("utf-8")
        elif etype == "answer_reset" and mode == "live":
            yield _openai_chunk(REVISED_SEPARATOR, completion_id).encode("utf-8")
        elif etype == "citation":
            citations.append(payload)
        elif etype == "error":
            yield _openai_error_chunk(payload)
            yield b"data: [DONE]\n\n"
            return
        elif etype == "done":
            if mode == "final":
                for piece in _chunk_answer(payload.get("answer") or ""):
                    yield _openai_chunk(piece, completion_id).encode("utf-8")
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
    scope = resolve_query_scope(db, principal, tenant_id=tenant_id, project_id=project_id)
    tenant_id, project_id = scope.tenant_id, scope.project_id
    audit_chat_query(
        db,
        actor_id=int(principal["id"]),
        tenant_id=tenant_id,
        project_id=project_id,
        resource_id=None,
        metadata={"scope_mode": scope.scope_mode, "route": "openai"},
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
        invoke_input = _build_invoke_input(chat_payload, [], processed_attachments, query_scope=scope)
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
            stop=RequestStopSignal(request),
        )

    if body.stream:
        return StreamingResponse(
            _adapt_contexto_sse_to_openai(source, completion_id, mode=settings.chat_v1_stream_mode),
            media_type="text/event-stream",
            headers={**SSE_HEADERS, "X-Contexto-Completion-Id": completion_id},
        )

    answer = ""
    citations: list[dict] = []
    async for kind, frame in _iter_contexto_frames(source):
        if kind != "event":
            continue
        payload = frame.get("payload") or {}
        if frame.get("type") == "citation":
            citations.append(payload)
        elif frame.get("type") == "error":
            error = {"code": payload.get("code") or "STREAM_FAILED", "message": payload.get("message") or "Stream failed"}
            return JSONResponse(status_code=502, content={"error": error})
        elif frame.get("type") == "done":
            answer = redact_pii(payload.get("answer") or "")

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
