import json
from collections.abc import AsyncGenerator
from datetime import datetime

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import compile_graph
from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Tenant
from app.models.schemas import ChatRequest
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)


def _save_messages_to_session(
    db: Session,
    session_id: int,
    user_id: int,
    user_message: str,
    assistant_message: str,
    parent_message_id: int | None = None,
) -> None:
    """Save user and assistant messages to a chat session."""
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if not session:
        logger.warning("chat_session_not_found", session_id=session_id)
        return

    user_msg = ChatMessageDB(session_id=session_id, role="user", content=user_message, parent_message_id=parent_message_id)
    assistant_msg = ChatMessageDB(session_id=session_id, role="assistant", content=assistant_message, parent_message_id=parent_message_id)
    db.add(user_msg)
    db.add(assistant_msg)

    session.updated_at = datetime.utcnow()
    
    if session.title == "New Chat" and len(user_message) > 0:
        session.title = user_message[:50] + ("..." if len(user_message) > 50 else "")

    db.commit()
    logger.info("messages_saved_to_session", session_id=session_id)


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
        session_id=payload.session_id,
    )
    logger.info("chat_request", message_length=len(payload.message), session_id=payload.session_id)
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])

    # If session_id provided, verify it belongs to user and load history from DB
    chat_history = [{"role": msg.role, "content": msg.content} for msg in payload.chat_history]
    
    if payload.session_id:
        session = db.scalar(
            select(ChatSession).where(
                ChatSession.id == payload.session_id,
                ChatSession.user_id == current_user["id"],
            )
        )
        if not session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
        
        enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])
        
        # Load existing messages from session if chat_history is empty
        if not chat_history:
            if payload.parent_message_id:
                # For threads, only load the parent message and thread replies
                parent_msg = db.scalar(
                    select(ChatMessageDB).where(
                        ChatMessageDB.id == payload.parent_message_id,
                        ChatMessageDB.session_id == payload.session_id
                    )
                )
                if parent_msg:
                    thread_msgs = db.scalars(
                        select(ChatMessageDB)
                        .where(
                            ChatMessageDB.session_id == payload.session_id,
                            ChatMessageDB.parent_message_id == payload.parent_message_id
                        )
                        .order_by(ChatMessageDB.created_at)
                    ).all()
                    
                    chat_history = [{"role": parent_msg.role, "content": parent_msg.content}] + \
                                 [{"role": m.role, "content": m.content} for m in thread_msgs]
            else:
                # For main chat, only load main thread messages
                existing_msgs = db.scalars(
                    select(ChatMessageDB)
                    .where(
                        ChatMessageDB.session_id == payload.session_id,
                        ChatMessageDB.parent_message_id.is_(None)
                    )
                    .order_by(ChatMessageDB.created_at)
                ).all()
                chat_history = [{"role": m.role, "content": m.content} for m in existing_msgs]

    agent = compile_graph()
    result = agent.invoke({
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "chat_history": chat_history,
    })

    tenant_names = db.scalars(select(Tenant.name).where(~Tenant.id.in_(current_user["tenant_ids"]))).all()
    final_answer = result["final_answer"].get("answer", "")
    result["final_answer"]["answer"] = redact_tenant_leaks(final_answer, list(tenant_names))
    
    # Auto-save messages to session if session_id provided
    if payload.session_id:
        safe_answer = redact_pii(result["final_answer"]["answer"])
        _save_messages_to_session(
            db=db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            assistant_message=safe_answer,
            parent_message_id=payload.parent_message_id,
        )

    logger.info(
        "chat_response_ready",
        confidence=result["final_answer"].get("confidence"),
        citation_count=len(result["final_answer"].get("citations", [])),
    )

    return StreamingResponse(_stream_solution(result["final_answer"]), media_type="text/event-stream")
