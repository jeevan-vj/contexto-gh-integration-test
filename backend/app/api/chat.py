import asyncio
import json
import queue
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.attachments import process_attachments
from app.agents.gatekeeper import gatekeeper_node
from app.agents.graph import get_graph
from app.agents.modes import normalize_agent_mode
from app.agents.stream_events import format_sse, is_agent_step_event, is_status_event
from app.api.deps import get_current_user, get_db
from app.api.deps_chat_auth import get_chat_principal
from app.config import get_settings
from app.llm.factory import get_available_chat_models
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Tenant
from app.models.schemas import ChatAttachmentOut, ChatMessage, ChatRequest
from app.rag.persona import load_persona_for_scope
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.query_scope import QueryScope, resolve_query_scope
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_isoformat, utc_now_naive

router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)


@router.get("/llm/models")
async def list_llm_models(current_user: dict = Depends(get_current_user)) -> list[dict]:
    """Return available chat LLM models based on configured credentials."""
    settings = get_settings()
    models = get_available_chat_models(settings)
    return models


ALLOWED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".pdf", ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml", ".toml",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs", ".html", ".css",
    ".sql", ".sh", ".rb", ".cpp", ".c", ".h",
    ".xlsx",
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


def _retrieved_chunk_ids(chunks: list[dict] | None) -> list[str]:
    ids: list[str] = []
    for chunk in chunks or []:
        chunk_id = chunk.get("id")
        if chunk_id is not None and str(chunk_id) not in ids:
            ids.append(str(chunk_id))
    return ids


def _save_messages_to_session(
    db: Session,
    session_id: int,
    user_id: int,
    user_message: str,
    assistant_message: str,
    parent_message_id: int | None = None,
    attachments_json: str | None = None,
    *,
    citations_json: str | None = None,
    confidence: float | None = None,
    model_id: str | None = None,
    node_timings_json: str | None = None,
    agent_trace_json: str | None = None,
    skip_user_message_save: bool = False,
) -> dict | None:
    """Save a completed exchange and return the persisted message and session metadata."""
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if not session:
        logger.warning("chat_session_not_found", session_id=session_id)
        return

    if not skip_user_message_save:
        user_msg = ChatMessageDB(
            session_id=session_id,
            role="user",
            content=user_message,
            parent_message_id=parent_message_id,
            attachments_json=attachments_json,
        )
        db.add(user_msg)
    else:
        user_msg = None
    assistant_msg = ChatMessageDB(
        session_id=session_id,
        role="assistant",
        content=assistant_message,
        parent_message_id=parent_message_id,
        citations_json=citations_json,
        confidence=confidence,
        model_id=model_id,
        node_timings_json=node_timings_json,
        agent_trace_json=agent_trace_json,
    )
    db.add(assistant_msg)

    session.updated_at = utc_now_naive()

    if session.title == "New Chat" and len(user_message) > 0:
        session.title = user_message[:50] + ("..." if len(user_message) > 50 else "")

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    if user_msg is not None:
        db.refresh(user_msg)
    db.refresh(assistant_msg)
    db.refresh(session)
    logger.info("messages_saved_to_session", session_id=session_id)
    return {
        "user_message_id": user_msg.id if user_msg is not None else None,
        "assistant_message_id": assistant_msg.id,
        "user_created_at": user_msg.created_at if user_msg is not None else None,
        "assistant_created_at": assistant_msg.created_at,
        "session": {
            "id": session.id,
            "title": session.title,
            "updated_at": session.updated_at,
            "is_resolved": session.is_resolved,
            "scope_mode": getattr(session, "scope_mode", None) or "scoped",
        },
    }


def _persistence_done_fields(persisted: dict) -> dict:
    """Serialize session persistence metadata into additive SSE done fields."""
    user_created_at = persisted["user_created_at"]
    assistant_created_at = persisted["assistant_created_at"]
    session = dict(persisted["session"])
    session["updated_at"] = utc_isoformat(session["updated_at"])
    return {
        "user_message_id": persisted["user_message_id"],
        "assistant_message_id": persisted["assistant_message_id"],
        "user_created_at": utc_isoformat(user_created_at) if user_created_at else None,
        "assistant_created_at": utc_isoformat(assistant_created_at),
        "session": session,
    }


def _sse_error(code: str, message: str) -> bytes:
    return format_sse("error", {"code": code, "message": message})


async def _stream_word_answer(
    answer: str,
    citations: list,
    confidence: float,
    node_timings: dict | None = None,
    extra_done_fields: dict | None = None,
    emit_done: bool = True,
) -> AsyncGenerator[bytes, None]:
    """Stream a complete answer word-by-word (clarify path or fallback)."""
    safe_answer = redact_pii(answer)
    for token in safe_answer.split(" "):
        yield format_sse("token", {"text": token + " "})
    for citation in citations:
        yield format_sse("citation", citation)
    if emit_done:
        done_payload: dict = {"confidence": confidence, "answer": safe_answer}
        if node_timings:
            done_payload["node_timings"] = node_timings
        if extra_done_fields:
            done_payload.update(extra_done_fields)
        yield format_sse("done", done_payload)


async def _stream_clarify_response(
    clarification: str,
    db: Session,
    payload: ChatRequest,
    current_user: dict,
    attachments_json_str: str | None,
) -> AsyncGenerator[bytes, None]:
    """Fast-path stream for gatekeeper clarification without full graph invoke."""
    yield format_sse("status", {"stage": "clarify", "message": "Preparing clarification…"})
    safe = redact_pii(clarification)
    async for chunk in _stream_word_answer(
        safe,
        [],
        1.0,
        emit_done=False,
    ):
        yield chunk

    done_payload: dict = {
        "confidence": 1.0,
        "answer": safe,
        "agent_mode": normalize_agent_mode(payload.agent_mode, research_mode=payload.research_mode),
    }
    if payload.session_id:
        persisted = _save_messages_to_session(
            db=db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            assistant_message=safe,
            parent_message_id=payload.parent_message_id,
            attachments_json=attachments_json_str,
            confidence=1.0,
            model_id=payload.model_id,
            skip_user_message_save=payload.skip_user_message_save,
        )
        if persisted is None:
            yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the completed chat session.")
            return
        done_payload.update(_persistence_done_fields(persisted))
    yield format_sse("done", done_payload)


async def _stream_chat_response(
    agent,
    invoke_input: dict,
    tenant_names: list[str],
    db: Session,
    payload: ChatRequest,
    current_user: dict,
    attachments_json_str: str | None,
    request: Request,
    query_scope: QueryScope | None = None,
) -> AsyncGenerator[bytes, None]:
    """Stream chat response with true LLM token streaming and pipeline status events."""
    if query_scope is not None and query_scope.is_all_authorized:
        searched = len(query_scope.searchable_tenant_ids)
        skipped = len(query_scope.skipped_scopes)
        msg = f"Searching {searched} authorized workspace(s)"
        if skipped:
            names = ", ".join(s.tenant_name for s in query_scope.skipped_scopes[:3])
            msg += f"; skipped {skipped} incompatible ({names})"
        yield format_sse("status", {"stage": "scope", "message": msg})

    stream_queue: queue.Queue = queue.Queue()
    config = {"configurable": {"stream_queue": stream_queue, "token_queue": stream_queue}}

    task = asyncio.create_task(asyncio.to_thread(agent.invoke, invoke_input, config))
    received_any_token = False
    result = None
    try:
        while True:
            if await request.is_disconnected():
                task.cancel()
                logger.info("chat_stream_client_disconnected")
                return

            try:
                item = await asyncio.to_thread(stream_queue.get, True, 0.5)
            except queue.Empty:
                if task.done():
                    try:
                        result = task.result()
                    except asyncio.CancelledError:
                        return
                    except Exception as exc:
                        logger.error("chat_invoke_failed", error=str(exc), exc_info=True)
                        yield _sse_error("STREAM_FAILED", "Something went wrong while processing your question.")
                        return
                    if not received_any_token and result:
                        answer = result.get("final_answer", {}).get("answer", "")
                        answer = redact_tenant_leaks(answer, tenant_names)
                        async for chunk in _stream_word_answer(
                            answer,
                            [],
                            result.get("final_answer", {}).get("confidence", 0.0),
                            emit_done=False,
                        ):
                            yield chunk
                    break
                continue

            if is_status_event(item):
                yield format_sse("status", {"stage": item["stage"], "message": item.get("message", "")})
                continue
            if is_agent_step_event(item):
                yield format_sse(
                    "agent_step",
                    {
                        "step": item.get("step", ""),
                        "detail": item.get("detail", ""),
                        "data": item.get("data"),
                        "mode": item.get("mode"),
                        "step_kind": item.get("step_kind"),
                    },
                )
                continue

            if item is None:
                try:
                    result = await task
                except asyncio.CancelledError:
                    return
                break

            received_any_token = True
            yield format_sse("token", {"text": item})

        if result is None:
            try:
                result = await task
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.error("chat_invoke_failed", error=str(exc), exc_info=True)
                yield _sse_error("STREAM_FAILED", "Something went wrong while processing your question.")
                return

        if result.get("error_node"):
            yield _sse_error("PIPELINE_ERROR", "Something went wrong while processing your question.")
            return

        final_answer = result.get("final_answer") or {}
        final_answer["answer"] = redact_tenant_leaks(final_answer.get("answer", ""), tenant_names)
        safe_answer = redact_pii(final_answer.get("answer", ""))
        citations = final_answer.get("citations", [])
        confidence = final_answer.get("confidence", 0.0)
        node_timings = result.get("node_timings")

        for citation in citations:
            yield format_sse("citation", citation)

        done_payload: dict = {"confidence": confidence, "answer": safe_answer}
        if node_timings:
            done_payload["node_timings"] = node_timings
        if result.get("retrieve_pass") is not None:
            done_payload["retrieve_pass"] = result["retrieve_pass"]
        if result.get("tool_call_count") is not None:
            done_payload["tool_call_count"] = result["tool_call_count"]
        if result.get("verification") is not None:
            done_payload["verification"] = result["verification"]
        if result.get("agent_steps") is not None:
            done_payload["agent_steps"] = result["agent_steps"]
        done_payload["web_search_used"] = result.get("web_search_used", False)
        done_payload["web_search_result_count"] = result.get("web_search_result_count", 0)
        done_payload["web_search_degraded"] = result.get("web_search_degraded", False)
        done_payload["context_graph_used"] = result.get("context_graph_used", False)
        done_payload["context_graph_result_count"] = result.get("context_graph_result_count", 0)
        done_payload["context_graph_latency_ms"] = result.get("context_graph_latency_ms", 0)
        done_payload["context_graph_degraded"] = result.get("context_graph_degraded", False)
        done_payload["agent_mode"] = result.get("agent_mode", "pipeline")
        if result.get("mode_summary") is not None:
            done_payload["mode_summary"] = result.get("mode_summary")

        if payload.session_id:
            persisted = _save_messages_to_session(
                db=db,
                session_id=payload.session_id,
                user_id=current_user["id"],
                user_message=payload.message,
                assistant_message=safe_answer,
                parent_message_id=payload.parent_message_id,
                attachments_json=attachments_json_str,
                citations_json=json.dumps(citations) if citations else None,
                confidence=confidence,
                model_id=payload.model_id,
                node_timings_json=json.dumps(node_timings) if node_timings else None,
                agent_trace_json=json.dumps(
                    {
                        "agent_mode": result.get("agent_mode"),
                        "mode_summary": result.get("mode_summary") or final_answer.get("mode_summary"),
                        "agent_steps": result.get("agent_steps") or [],
                        "verification": result.get("verification") or final_answer.get("verification"),
                        "web_search_used": result.get("web_search_used", False),
                        "web_search_result_count": result.get("web_search_result_count", 0),
                        "web_search_degraded": result.get("web_search_degraded", False),
                        "context_graph_used": result.get("context_graph_used", False),
                        "context_graph_result_count": result.get("context_graph_result_count", 0),
                        "context_graph_latency_ms": result.get("context_graph_latency_ms", 0),
                        "context_graph_degraded": result.get("context_graph_degraded", False),
                        "cited_chunk_ids": [str(c["id"]) for c in citations if c.get("id")],
                        "retrieved_chunk_ids": _retrieved_chunk_ids(result.get("retrieved_chunks")),
                    }
                ),
                skip_user_message_save=payload.skip_user_message_save,
            )
            if persisted is None:
                yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the completed chat session.")
                return
            done_payload.update(_persistence_done_fields(persisted))

        yield format_sse("done", done_payload)
        logger.info("chat_response_ready", confidence=confidence, citation_count=len(citations))

    except asyncio.CancelledError:
        task.cancel()
        raise
    except Exception as e:
        logger.error("chat_stream_error", error=str(e), exc_info=True)
        yield _sse_error("STREAM_FAILED", "Stream failed")
    finally:
        if not task.done():
            task.cancel()


def _build_invoke_input(
    payload: ChatRequest,
    chat_history: list[dict],
    processed_attachments: list[dict],
    *,
    persona_prompt: str | None = None,
    query_scope: QueryScope | None = None,
) -> dict:
    resolved_mode = normalize_agent_mode(
        payload.agent_mode,
        research_mode=payload.research_mode,
        default_mode=get_settings().agent_default_mode,
    )
    scope = query_scope
    invoke: dict = {
        "message": payload.message,
        "tenant_id": payload.tenant_id if scope is None else scope.tenant_id,
        "project_id": payload.project_id if scope is None else scope.project_id,
        "scope_mode": payload.scope_mode if scope is None else scope.scope_mode,
        "chat_history": chat_history,
        "attachments": processed_attachments,
        "model_id": payload.model_id,
        "agent_mode": resolved_mode,
        "persona_prompt": persona_prompt,
        "research_mode": payload.research_mode,
        "web_search_requested": payload.web_search,
    }
    if scope is not None:
        invoke["authorized_tenant_ids"] = list(scope.authorized_tenant_ids)
        invoke["searchable_tenant_ids"] = list(scope.searchable_tenant_ids)
        invoke["scope_labels"] = [
            {
                "tenant_id": label.tenant_id,
                "tenant_name": label.tenant_name,
                "project_id": label.project_id,
                "project_name": label.project_name,
            }
            for label in scope.scope_labels
        ]
        invoke["skipped_scopes"] = [
            {
                "tenant_id": skipped.tenant_id,
                "tenant_name": skipped.tenant_name,
                "reason": skipped.reason,
            }
            for skipped in scope.skipped_scopes
        ]
        invoke["tenant_names"] = dict(scope.tenant_names)
        invoke["project_names"] = dict(scope.project_names)
    return invoke


def _validate_explicit_web_search(payload: ChatRequest, settings) -> None:
    if not payload.web_search:
        return

    resolved_mode = normalize_agent_mode(
        payload.agent_mode,
        research_mode=payload.research_mode,
        default_mode=settings.agent_default_mode,
    )
    if resolved_mode == "policy_compliance" and settings.policy_mode_strict:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Web search is not available in strict policy compliance mode.",
        )

    api_key = getattr(settings, "tavily_api_key", "")
    if not settings.rag_web_search_enabled or not isinstance(api_key, str) or not api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Web search is unavailable because the server is not configured for Tavily.",
        )


def _gatekeeper_precheck(
    payload: ChatRequest,
    chat_history: list[dict],
    processed_attachments: list[dict],
) -> dict:
    """Run gatekeeper only to detect clarify fast-path."""
    pre_state = {
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "scope_mode": payload.scope_mode,
        "chat_history": chat_history,
        "attachments": processed_attachments,
    }
    return gatekeeper_node(pre_state)


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    request: Request,
    current_user: dict = Depends(get_chat_principal),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    query_scope = resolve_query_scope(
        db,
        current_user,
        scope_mode=payload.scope_mode,
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
    )
    payload = payload.model_copy(
        update={
            "scope_mode": query_scope.scope_mode,
            "tenant_id": query_scope.tenant_id,
            "project_id": query_scope.project_id,
        }
    )

    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    structlog.contextvars.bind_contextvars(
        user_id=current_user["id"],
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        scope_mode=payload.scope_mode,
        session_id=payload.session_id,
        request_id=request_id,
    )
    logger.info(
        "chat_request",
        message_length=len(payload.message),
        session_id=payload.session_id,
        scope_mode=payload.scope_mode,
        searchable_tenants=list(query_scope.searchable_tenant_ids),
    )

    from app.security.rate_limit import check_tenant_rate_limit, check_user_rate_limit  # noqa: PLC0415

    settings = get_settings()
    _validate_explicit_web_search(payload, settings)
    if query_scope.is_all_authorized:
        check_user_rate_limit(
            user_id=int(current_user["id"]),
            limit=settings.rate_limit_chat_per_minute,
            window_seconds=60,
            enabled=settings.rate_limit_enabled,
            key_prefix="generic_chat",
        )
    else:
        assert payload.tenant_id is not None
        check_tenant_rate_limit(
            tenant_id=payload.tenant_id,
            limit=settings.rate_limit_chat_per_minute,
            window_seconds=60,
            enabled=settings.rate_limit_enabled,
        )

    chat_history = [{"role": msg.role, "content": msg.content} for msg in payload.chat_history]
    effective_message = payload.message
    effective_parent_id = payload.parent_message_id
    skip_user_save = payload.skip_user_message_save

    if payload.session_id and payload.regenerate_assistant_message_id:
        from app.api.chat_session_ops import _prepare_regenerate  # noqa: PLC0415

        prepared = _prepare_regenerate(
            db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            assistant_message_id=payload.regenerate_assistant_message_id,
        )
        if not prepared:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
        effective_message, chat_history, effective_parent_id, skip_user_save = prepared
    elif payload.session_id and payload.edit_user_message_id:
        from app.api.chat_session_ops import _prepare_edit_branch  # noqa: PLC0415

        prepared = _prepare_edit_branch(
            db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message_id=payload.edit_user_message_id,
            new_content=payload.message,
        )
        if not prepared:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
        effective_message, chat_history, effective_parent_id, skip_user_save = prepared

    payload = payload.model_copy(
        update={
            "message": effective_message,
            "parent_message_id": effective_parent_id,
            "skip_user_message_save": skip_user_save,
            "chat_history": [
                ChatMessage(role=m["role"], content=m["content"])  # type: ignore[arg-type]
                for m in chat_history
            ],
        }
    )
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

        session_mode = getattr(session, "scope_mode", None) or "scoped"
        if session_mode != payload.scope_mode:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Chat scope_mode does not match the selected session",
            )
        if session_mode == "all_authorized":
            if not current_user.get("tenant_ids"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="No authorized workspaces available for generic chat",
                )
        else:
            if session.tenant_id is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
            enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])
            if payload.tenant_id != session.tenant_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Chat tenant_id does not match the selected session",
                )
            if (
                session.project_id is not None
                and payload.project_id is not None
                and payload.project_id != session.project_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Chat project_id does not match the selected session",
                )

        if not chat_history:
            if payload.parent_message_id:
                parent_msg = db.scalar(
                    select(ChatMessageDB).where(
                        ChatMessageDB.id == payload.parent_message_id,
                        ChatMessageDB.session_id == payload.session_id,
                    )
                )
                if parent_msg:
                    thread_msgs = db.scalars(
                        select(ChatMessageDB)
                        .where(
                            ChatMessageDB.session_id == payload.session_id,
                            ChatMessageDB.parent_message_id == payload.parent_message_id,
                        )
                        .order_by(ChatMessageDB.created_at)
                    ).all()
                    chat_history = [{"role": parent_msg.role, "content": parent_msg.content}] + [
                        {"role": m.role, "content": m.content} for m in thread_msgs
                    ]
            else:
                existing_msgs = db.scalars(
                    select(ChatMessageDB)
                    .where(
                        ChatMessageDB.session_id == payload.session_id,
                        ChatMessageDB.parent_message_id.is_(None),
                    )
                    .order_by(ChatMessageDB.created_at)
                ).all()
                chat_history = [{"role": m.role, "content": m.content} for m in existing_msgs]

    processed_attachments: list[dict] = []
    attachments_json_str: str | None = None
    if payload.attachments:
        if payload.scope_mode == "all_authorized":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="attachments are not supported in all_authorized (generic) chat",
            )
        settings = get_settings()
        processed_attachments = process_attachments(
            [a.model_dump() for a in payload.attachments],
            settings.local_storage_dir,
        )
        attachments_json_str = json.dumps([a.model_dump() for a in payload.attachments])

    pre_state = _gatekeeper_precheck(payload, chat_history, processed_attachments)
    if pre_state.get("needs_clarification"):
        clarification = pre_state.get("clarification") or "Can you clarify your question?"
        return StreamingResponse(
            _stream_clarify_response(
                clarification,
                db,
                payload,
                current_user,
                attachments_json_str,
            ),
            media_type="text/event-stream",
        )

    persona_prompt = None
    if not query_scope.is_all_authorized and payload.tenant_id is not None:
        persona_prompt = load_persona_for_scope(db, payload.tenant_id, payload.project_id)
    agent = get_graph()
    invoke_input = _build_invoke_input(
        payload,
        chat_history,
        processed_attachments,
        persona_prompt=persona_prompt,
        query_scope=query_scope,
    )
    membership = current_user["tenant_ids"] or [-1]
    other_tenant_names = list(
        db.scalars(select(Tenant.name).where(~Tenant.id.in_(membership))).all()
    )

    return StreamingResponse(
        _stream_chat_response(
            agent=agent,
            invoke_input=invoke_input,
            tenant_names=other_tenant_names,
            db=db,
            payload=payload,
            current_user=current_user,
            attachments_json_str=attachments_json_str,
            request=request,
            query_scope=query_scope,
        ),
        media_type="text/event-stream",
    )
