import asyncio
import json
import queue
import threading
import time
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
from app.agents.stream_events import (
    SSE_HEADERS,
    SSE_PING,
    STREAM_END,  # noqa: TID251
    ChatCancelled,
    format_sse,
    is_agent_step_event,
    is_answer_reset_event,
    is_status_event,
    is_stream_end,
)
from app.api.chat_persistence import (
    VISIBLE_IN_HISTORY,
    TurnIntent,
    TurnRecord,
    finalize_turn,
    start_turn,
)
from app.api.chat_session_ops import PreparedTurn, _prepare_edit_branch, _prepare_regenerate
from app.api.deps import get_current_user, get_db
from app.api.deps_chat_auth import get_chat_principal
from app.chat_runs.event_log import RunEventLog, get_run_event_log
from app.chat_runs.manager import run_registry
from app.chat_runs.runner import RunStopSignal, StopSignal, pump_run
from app.chat_runs.stream import tail_run
from app.config import get_settings
from app.context_graph.search import resolution_display
from app.llm.errors import GENERIC as GENERIC_PROVIDER_ERROR
from app.llm.errors import classify_llm_error
from app.llm.factory import get_available_chat_models
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Tenant
from app.models.schemas import ChatAttachmentOut, ChatRequest
from app.rag.persona import load_persona_for_scope
from app.security.audit import audit_chat_query
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.query_scope import QueryScope, resolve_query_scope
from app.security.stream_redactor import StreamRedactor
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_isoformat

router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)

MAX_MERGED_TOKEN_CHARS = 2048
PLAIN_TURN = TurnIntent()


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


def _sse_error(code: str, message: str, retryable: bool = True) -> bytes:
    return format_sse("error", {"code": code, "message": message, "retryable": retryable})


def _sse_provider_error(info: dict) -> bytes:
    return _sse_error(info["code"], info["message"], info["retryable"])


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
    *,
    intent: TurnIntent = PLAIN_TURN,
    run_id: str | None = None,
) -> AsyncGenerator[bytes, None]:
    """Fast-path stream for gatekeeper clarification without full graph invoke."""
    run_id = run_id or str(uuid.uuid4())
    turn: TurnRecord | None = None
    if payload.session_id:
        turn = start_turn(
            db,
            run_id=run_id,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            parent_message_id=payload.parent_message_id,
            attachments_json=attachments_json_str,
            model_id=payload.model_id,
            intent=intent,
        )
        if turn is None:
            yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the chat session.", retryable=False)
            return
    yield _run_started_frame(run_id, turn)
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
        "run_id": run_id,
    }
    if turn is not None:
        persisted = finalize_turn(turn, status="completed", content=safe, confidence=1.0)
        if persisted is None:
            yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the completed chat session.")
            return
        done_payload.update(_persistence_done_fields(persisted))
    yield format_sse("done", done_payload)


def _run_started_frame(run_id: str, turn: TurnRecord | None) -> bytes:
    return format_sse(
        "run_started",
        {
            "run_id": run_id,
            "user_message_id": turn.user_message_id if turn else None,
            "assistant_message_id": turn.assistant_message_id if turn else None,
            "user_created_at": utc_isoformat(turn.user_created_at) if turn and turn.user_created_at else None,
        },
    )


def _finalize_unfinished_turn(
    turn: TurnRecord, redactor: StreamRedactor, error_code: str | None, interrupt_reason: str | None
) -> None:
    """Terminal write for Stop, disconnect and errors. Runs in a generator `finally`, so it never raises."""
    status = "failed" if error_code else "interrupted"
    trace = {"error_code": error_code} if error_code else {"interrupt_reason": interrupt_reason or "disconnect_timeout"}
    try:
        finalize_turn(
            turn,
            status=status,
            content=redactor.emitted + redactor.flush(),
            agent_trace_json=json.dumps(trace),
        )
    except Exception as exc:
        logger.error("chat_turn_finalize_failed", run_id=turn.run_id, status=status, error=str(exc), exc_info=True)


def _invoke_graph_to_queue(agent, invoke_input: dict, config: dict, stream_queue: queue.Queue) -> dict:
    try:
        return agent.invoke(invoke_input, config)
    finally:
        stream_queue.put(STREAM_END)


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def _drain_queued_tokens(first: str, stream_queue: queue.Queue) -> tuple[str, object | None]:
    """Merge tokens already waiting in the queue; return the merged text and the first non-token item."""
    parts = [first]
    size = len(first)
    while size < MAX_MERGED_TOKEN_CHARS:
        try:
            item = stream_queue.get_nowait()
        except queue.Empty:
            break
        if not isinstance(item, str):
            return "".join(parts), item
        parts.append(item)
        size += len(item)
    return "".join(parts), None


def _token_frames(text: str) -> list[bytes]:
    return [
        format_sse("token", {"text": text[i : i + MAX_MERGED_TOKEN_CHARS]})
        for i in range(0, len(text), MAX_MERGED_TOKEN_CHARS)
    ]


def _frames_for_item(item, redactor: StreamRedactor) -> list[bytes]:
    if is_answer_reset_event(item):
        redactor.reset()
        return [format_sse("answer_reset", {"reason": item["reason"], "pass": item["pass"]})]
    if is_status_event(item):
        frames = _token_frames(redactor.flush())
        frames.append(format_sse("status", {"stage": item["stage"], "message": item.get("message", "")}))
        return frames
    if is_agent_step_event(item):
        frames = _token_frames(redactor.flush())
        frames.append(
            format_sse(
                "agent_step",
                {
                    "step": item.get("step", ""),
                    "detail": item.get("detail", ""),
                    "data": item.get("data"),
                    "mode": item.get("mode"),
                    "step_kind": item.get("step_kind"),
                },
            )
        )
        return frames
    return _token_frames(redactor.feed(item))


async def _stream_chat_response(
    agent,
    invoke_input: dict,
    tenant_names: list[str],
    db: Session,
    payload: ChatRequest,
    current_user: dict,
    attachments_json_str: str | None,
    stop: StopSignal,
    query_scope: QueryScope | None = None,
    *,
    intent: TurnIntent = PLAIN_TURN,
    run_id: str | None = None,
) -> AsyncGenerator[bytes, None]:
    """Stream chat response with true LLM token streaming and pipeline status events."""
    run_id = run_id or str(uuid.uuid4())
    turn: TurnRecord | None = None
    if payload.session_id:
        turn = start_turn(
            db,
            run_id=run_id,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            parent_message_id=payload.parent_message_id,
            attachments_json=attachments_json_str,
            model_id=payload.model_id,
            intent=intent,
        )
        if turn is None:
            yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the chat session.", retryable=False)
            return
    yield _run_started_frame(run_id, turn)

    if query_scope is not None and query_scope.is_all_authorized:
        searched = len(query_scope.searchable_tenant_ids)
        skipped = len(query_scope.skipped_scopes)
        msg = f"Searching {searched} authorized workspace(s)"
        if skipped:
            names = ", ".join(s.tenant_name for s in query_scope.skipped_scopes[:3])
            msg += f"; skipped {skipped} incompatible ({names})"
        yield format_sse("status", {"stage": "scope", "message": msg})

    stream_queue: queue.Queue = queue.Queue()
    cancel_event = threading.Event()
    config = {
        "configurable": {"stream_queue": stream_queue, "token_queue": stream_queue, "cancel_event": cancel_event}
    }

    task = asyncio.create_task(asyncio.to_thread(_invoke_graph_to_queue, agent, invoke_input, config, stream_queue))
    redactor = StreamRedactor(tenant_names)
    heartbeat_seconds = get_settings().chat_sse_heartbeat_seconds
    last_sent = time.monotonic()
    pending_item = None
    finalized = turn is None
    error_code: str | None = None
    interrupt_reason: str | None = None
    try:
        while True:
            interrupt_reason = await stop.stop_reason()
            if interrupt_reason:
                cancel_event.set()
                logger.info("chat_run_stopped", reason=interrupt_reason, streamed_chars=len(redactor.emitted))
                return

            if pending_item is not None:
                item, pending_item = pending_item, None
            else:
                try:
                    item = await asyncio.to_thread(stream_queue.get, True, 0.5)
                except queue.Empty:
                    if time.monotonic() - last_sent >= heartbeat_seconds:
                        last_sent = time.monotonic()
                        yield SSE_PING
                    continue

            if is_stream_end(item):
                for frame in _token_frames(redactor.flush()):
                    yield frame
                break
            if isinstance(item, str):
                item, pending_item = _drain_queued_tokens(item, stream_queue)

            frames = _frames_for_item(item, redactor)
            for frame in frames:
                yield frame
            if frames:
                last_sent = time.monotonic()

        try:
            result = await task
        except (asyncio.CancelledError, ChatCancelled):
            logger.info("chat_run_cancelled", node="route", streamed_chars=len(redactor.emitted))
            return
        except Exception as exc:
            info = classify_llm_error(exc)
            logger.error("chat_invoke_failed", error=str(exc), error_code=info.code, exc_info=True)
            if info is GENERIC_PROVIDER_ERROR:
                error_code = "STREAM_FAILED"
                yield _sse_error(error_code, info.message)
            else:
                error_code = info.code
                yield _sse_provider_error(info.as_dict())
            return

        streamed_text = redactor.emitted
        if not streamed_text and result and not result.get("error_node"):
            answer = redact_pii(redact_tenant_leaks(result.get("final_answer", {}).get("answer", ""), tenant_names))
            async for chunk in _stream_word_answer(
                answer,
                [],
                result.get("final_answer", {}).get("confidence", 0.0),
                emit_done=False,
            ):
                yield chunk

        if result.get("error_node"):
            detail = result.get("error_detail") or GENERIC_PROVIDER_ERROR.as_dict()
            error_code = detail["code"]
            yield _sse_provider_error(detail)
            return

        final_answer = result.get("final_answer") or {}
        final_answer["answer"] = redact_tenant_leaks(final_answer.get("answer", ""), tenant_names)
        safe_answer = redact_pii(final_answer.get("answer", ""))
        citations = final_answer.get("citations", [])
        confidence = final_answer.get("confidence", 0.0)
        node_timings = result.get("node_timings")

        for citation in citations:
            yield format_sse("citation", citation)

        done_payload: dict = {
            "confidence": confidence,
            "answer": safe_answer,
            "answer_revised": bool(streamed_text) and _normalize_ws(streamed_text) != _normalize_ws(safe_answer),
        }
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
        graph_facts = resolution_display(result.get("retrieved_chunks"))
        done_payload.update(graph_facts)
        done_payload["agent_mode"] = result.get("agent_mode", "pipeline")
        if result.get("mode_summary") is not None:
            done_payload["mode_summary"] = result.get("mode_summary")

        done_payload["run_id"] = run_id
        if turn is not None:
            finalized = True
            persisted = finalize_turn(
                turn,
                status="completed",
                content=safe_answer,
                citations_json=json.dumps(citations) if citations else None,
                confidence=confidence,
                node_timings_json=json.dumps(node_timings) if node_timings else None,
                agent_trace_json=json.dumps(
                    {
                        "answer_revised": done_payload["answer_revised"],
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
                        **resolution_display(result.get("retrieved_chunks")),
                        "cited_chunk_ids": [str(c["id"]) for c in citations if c.get("id")],
                        "retrieved_chunk_ids": _retrieved_chunk_ids(result.get("retrieved_chunks")),
                    }
                ),
            )
            if persisted is None:
                yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the completed chat session.")
                return
            done_payload.update(_persistence_done_fields(persisted))

        yield format_sse("done", done_payload)
        logger.info("chat_response_ready", confidence=confidence, citation_count=len(citations))

    except asyncio.CancelledError:
        cancel_event.set()
        task.cancel()
        raise
    except Exception as e:
        logger.error("chat_stream_error", error=str(e), exc_info=True)
        error_code = "STREAM_FAILED"
        yield _sse_error(error_code, "Stream failed")
    finally:
        if not task.done():
            cancel_event.set()
            task.cancel()
        if not finalized:
            _finalize_unfinished_turn(turn, redactor, error_code, interrupt_reason)


def _build_invoke_input(
    payload: ChatRequest,
    chat_history: list[dict],
    processed_attachments: list[dict],
    *,
    persona_prompt: str | None = None,
    query_scope: QueryScope | None = None,
    task_id: int | None = None,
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
        "task_id": task_id,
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
        if scope.allowed_project_ids is not None:
            invoke["allowed_project_ids"] = list(scope.allowed_project_ids)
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
    audit_chat_query(
        db,
        actor_id=int(current_user["id"]),
        tenant_id=query_scope.tenant_id,
        project_id=query_scope.project_id,
        resource_id=str(payload.session_id) if payload.session_id else None,
        metadata={"scope_mode": query_scope.scope_mode},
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
    run_id = str(uuid.uuid4())
    structlog.contextvars.bind_contextvars(run_id=run_id)
    intent = PLAIN_TURN
    prepared: PreparedTurn | None = None
    if payload.session_id and payload.regenerate_assistant_message_id:
        prepared = _prepare_regenerate(
            db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            assistant_message_id=payload.regenerate_assistant_message_id,
        )
        if not prepared:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    elif payload.session_id and payload.edit_user_message_id:
        prepared = _prepare_edit_branch(
            db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message_id=payload.edit_user_message_id,
            new_content=payload.message,
        )
        if not prepared:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    update: dict = {"skip_user_message_save": False}
    if prepared is not None:
        intent = prepared.intent
        update = {
            "message": prepared.message,
            "parent_message_id": prepared.parent_message_id,
            "skip_user_message_save": True,
            "chat_history": prepared.history,
        }
    payload = payload.model_copy(update=update)
    chat_history = [{"role": msg.role, "content": msg.content} for msg in payload.chat_history]
    session_task_id: int | None = None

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
            # Task-scoped conversation memory recall (ADR-0007); only for scoped sessions.
            session_task_id = session.task_id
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
                            VISIBLE_IN_HISTORY,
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
                        VISIBLE_IN_HISTORY,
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

    log = get_run_event_log()
    await log.touch_subscriber(run_id)
    stop = RunStopSignal(log, run_id, settings.chat_disconnect_grace_seconds)
    run_db = Session(bind=db.get_bind())

    pre_state = _gatekeeper_precheck(payload, chat_history, processed_attachments)
    if pre_state.get("needs_clarification"):
        clarification = pre_state.get("clarification") or "Can you clarify your question?"
        frames = _stream_clarify_response(
            clarification,
            run_db,
            payload,
            current_user,
            attachments_json_str,
            intent=intent,
            run_id=run_id,
        )
        return _start_run_response(log, run_id, frames, stop, run_db)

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
        task_id=session_task_id,
    )
    membership = current_user["tenant_ids"] or [-1]
    other_tenant_names = list(
        db.scalars(select(Tenant.name).where(~Tenant.id.in_(membership))).all()
    )

    frames = _stream_chat_response(
        agent=agent,
        invoke_input=invoke_input,
        tenant_names=other_tenant_names,
        db=run_db,
        payload=payload,
        current_user=current_user,
        attachments_json_str=attachments_json_str,
        stop=stop,
        query_scope=query_scope,
        intent=intent,
        run_id=run_id,
    )
    return _start_run_response(log, run_id, frames, stop, run_db)


async def _produce_run(
    log: RunEventLog, run_id: str, frames: AsyncGenerator[bytes, None], stop: StopSignal, run_db: Session
) -> None:
    try:
        await pump_run(log, run_id, frames, stop)
    finally:
        run_db.close()


def _start_run_response(
    log: RunEventLog, run_id: str, frames: AsyncGenerator[bytes, None], stop: StopSignal, run_db: Session
) -> StreamingResponse:
    """The run outlives this response: reloads and other tabs reattach through `/api/chat/runs/{run_id}/events`."""
    run_registry.start(run_id, _produce_run(log, run_id, frames, stop, run_db))
    return StreamingResponse(
        tail_run(log, run_id, 0, heartbeat_seconds=get_settings().chat_sse_heartbeat_seconds),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
