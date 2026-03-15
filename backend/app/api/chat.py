import asyncio
import json
import queue
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.attachments import process_attachments
from app.agents.graph import get_graph
from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.llm.factory import get_available_chat_models
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Tenant
from app.models.schemas import ChatAttachmentOut, ChatRequest
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)


@router.get("/llm/models")
async def list_llm_models(current_user: dict = Depends(get_current_user)) -> list[dict]:
    """Return available chat LLM models based on configured credentials."""
    settings = get_settings()
    models = get_available_chat_models(settings)
    return models


ALLOWED_EXTENSIONS = {
    # Images
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    # Documents
    ".pdf", ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml", ".toml",
    # Code
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs", ".html", ".css",
    ".sql", ".sh", ".rb", ".cpp", ".c", ".h",
    # Spreadsheets
    ".xlsx",
    # Logs
    ".log",
}

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


@router.post("/chat/upload", response_model=ChatAttachmentOut)
async def upload_chat_attachment(
    tenant_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
) -> ChatAttachmentOut:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    filename = file.filename or "upload.bin"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{ext}' is not supported. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Maximum size is {MAX_FILE_SIZE // (1024 * 1024)}MB.",
        )

    attachment_id = uuid.uuid4().hex[:16]
    safe_filename = f"{attachment_id}_{filename}"

    settings = get_settings()
    dest_dir = Path(settings.local_storage_dir).resolve() / str(tenant_id) / "chat-attachments"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / safe_filename
    dest_path.write_bytes(contents)

    url = f"/api/chat/attachments/{tenant_id}/{attachment_id}/{filename}"
    logger.info("chat_attachment_uploaded", tenant_id=tenant_id, filename=filename, size=len(contents))

    return ChatAttachmentOut(
        id=attachment_id,
        url=url,
        filename=filename,
        content_type=file.content_type or "application/octet-stream",
        size=len(contents),
    )


@router.get("/chat/attachments/{tenant_id}/{attachment_id}/{filename:path}")
def serve_chat_attachment(
    tenant_id: int,
    attachment_id: str,
    filename: str,
    current_user: dict = Depends(get_current_user),
) -> FileResponse:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    settings = get_settings()
    safe_filename = f"{attachment_id}_{filename}"
    file_path = Path(settings.local_storage_dir).resolve() / str(tenant_id) / "chat-attachments" / safe_filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Attachment not found")

    return FileResponse(path=file_path, filename=filename)


def _save_messages_to_session(
    db: Session,
    session_id: int,
    user_id: int,
    user_message: str,
    assistant_message: str,
    parent_message_id: int | None = None,
    attachments_json: str | None = None,
) -> None:
    """Save user and assistant messages to a chat session."""
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if not session:
        logger.warning("chat_session_not_found", session_id=session_id)
        return

    user_msg = ChatMessageDB(
        session_id=session_id,
        role="user",
        content=user_message,
        parent_message_id=parent_message_id,
        attachments_json=attachments_json,
    )
    assistant_msg = ChatMessageDB(session_id=session_id, role="assistant", content=assistant_message, parent_message_id=parent_message_id)
    db.add(user_msg)
    db.add(assistant_msg)

    session.updated_at = datetime.utcnow()
    
    if session.title == "New Chat" and len(user_message) > 0:
        session.title = user_message[:50] + ("..." if len(user_message) > 50 else "")

    db.commit()
    logger.info("messages_saved_to_session", session_id=session_id)


async def _stream_solution(data: dict, *, node_timings: dict | None = None) -> AsyncGenerator[bytes, None]:
    """Fallback: stream answer word-by-word (for clarify path or when no tokens received)."""
    answer = data.get("answer", "")
    citations = data.get("citations", [])
    confidence = data.get("confidence", 0.0)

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

    done_payload: dict = {"confidence": confidence}
    if node_timings:
        done_payload["node_timings"] = node_timings
    yield f"data: {json.dumps({'type': 'done', 'payload': done_payload})}\n\n".encode("utf-8")
    logger.info("streaming_complete", token_count=token_count, citation_count=len(citations))


async def _stream_chat_response(
    agent,
    invoke_input: dict,
    tenant_names: list[str],
    db: Session,
    payload: ChatRequest,
    current_user: dict,
    attachments_json_str: str | None,
) -> AsyncGenerator[bytes, None]:
    """Stream chat response with true LLM token streaming. Falls back to simulated for clarify path."""
    token_queue: queue.Queue = queue.Queue()
    config = {"configurable": {"token_queue": token_queue}}

    task = asyncio.create_task(asyncio.to_thread(agent.invoke, invoke_input, config))
    received_any_token = False

    try:
        while True:
            try:
                item = await asyncio.to_thread(token_queue.get, True, 0.5)
            except queue.Empty:
                if task.done():
                    result = task.result()
                    if not received_any_token:
                        answer = result["final_answer"].get("answer", "")
                        answer = redact_tenant_leaks(answer, tenant_names)
                        safe = redact_pii(answer)
                        for token in safe.split(" "):
                            payload_bytes = {"type": "token", "payload": {"text": token + " "}}
                            yield f"data: {json.dumps(payload_bytes)}\n\n".encode("utf-8")
                    break
                continue

            if item is None:
                result = await task
                break

            received_any_token = True
            yield f"data: {json.dumps({'type': 'token', 'payload': {'text': item}})}\n\n".encode("utf-8")
    except Exception as e:
        logger.error("chat_stream_error", error=str(e), exc_info=True)
        yield f"data: {json.dumps({'type': 'error', 'payload': {'message': 'Stream failed'}})}\n\n".encode("utf-8")
        return

    final_answer = result["final_answer"]
    final_answer["answer"] = redact_tenant_leaks(final_answer.get("answer", ""), tenant_names)
    citations = final_answer.get("citations", [])
    confidence = final_answer.get("confidence", 0.0)
    node_timings = result.get("node_timings")

    for citation in citations:
        yield f"data: {json.dumps({'type': 'citation', 'payload': citation})}\n\n".encode("utf-8")

    done_payload: dict = {"confidence": confidence}
    if node_timings:
        done_payload["node_timings"] = node_timings
    yield f"data: {json.dumps({'type': 'done', 'payload': done_payload})}\n\n".encode("utf-8")

    if payload.session_id:
        safe_answer = redact_pii(final_answer["answer"])
        _save_messages_to_session(
            db=db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            assistant_message=safe_answer,
            parent_message_id=payload.parent_message_id,
            attachments_json=attachments_json_str,
        )

    logger.info(
        "chat_response_ready",
        confidence=confidence,
        citation_count=len(citations),
    )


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

    # Process attachments if present
    processed_attachments: list[dict] = []
    attachments_json_str: str | None = None
    if payload.attachments:
        settings = get_settings()
        processed_attachments = process_attachments(
            [a.model_dump() for a in payload.attachments],
            settings.local_storage_dir,
        )
        attachments_json_str = json.dumps([a.model_dump() for a in payload.attachments])

    agent = get_graph()
    invoke_input = {
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "chat_history": chat_history,
        "attachments": processed_attachments,
        "model_id": payload.model_id,
    }
    other_tenant_names = list(db.scalars(select(Tenant.name).where(~Tenant.id.in_(current_user["tenant_ids"]))).all())

    return StreamingResponse(
        _stream_chat_response(
            agent=agent,
            invoke_input=invoke_input,
            tenant_names=other_tenant_names,
            db=db,
            payload=payload,
            current_user=current_user,
            attachments_json_str=attachments_json_str,
        ),
        media_type="text/event-stream",
    )
