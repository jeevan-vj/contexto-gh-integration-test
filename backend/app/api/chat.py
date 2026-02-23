import json
from collections.abc import AsyncGenerator

import structlog
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import compile_graph
from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.models.db import Tenant
from app.models.schemas import ChatRequest
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)


async def _stream_solution(data: dict) -> AsyncGenerator[bytes, None]:
    answer = data.get("answer", "")
    citations = data.get("citations", [])

    safe_answer = redact_pii(answer)
    logger.info("streaming_started", answer_length=len(safe_answer), citation_count=len(citations))

    token_count = 0
    for token in safe_answer.split(" "):
        payload = {"type": "token", "payload": {"text": token + " "}}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
        token_count += 1

    for citation in citations:
        payload = {"type": "citation", "payload": citation}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")

    yield b'data: {"type":"done","payload":{}}\n\n'
    logger.info("streaming_complete", token_count=token_count, citation_count=len(citations))


@router.post("/chat")
async def chat(payload: ChatRequest, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> StreamingResponse:
    structlog.contextvars.bind_contextvars(
        user_id=current_user["id"],
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
    )
    logger.info("chat_request", message_length=len(payload.message))
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])

    agent = compile_graph()
    result = agent.invoke({"message": payload.message, "tenant_id": payload.tenant_id, "project_id": payload.project_id})

    tenant_names = db.scalars(select(Tenant.name).where(~Tenant.id.in_(current_user["tenant_ids"]))).all()
    result["final_answer"]["answer"] = redact_tenant_leaks(result["final_answer"].get("answer", ""), list(tenant_names))
    logger.info(
        "chat_response_ready",
        confidence=result["final_answer"].get("confidence"),
        citation_count=len(result["final_answer"].get("citations", [])),
    )

    return StreamingResponse(_stream_solution(result["final_answer"]), media_type="text/event-stream")
