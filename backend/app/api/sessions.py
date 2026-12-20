import json
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, orm, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Task
from app.models.schemas import (
    ChatMessageOut,
    ChatMessagesPageOut,
    ChatSessionDetailOut,
    ChatSessionOut,
    Citation,
    CreateChatSessionRequest,
    ThreadOut,
    UpdateChatSessionRequest,
)
from app.security.query_scope import _validate_project_belongs_to_tenant
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_now_naive

router = APIRouter(prefix="/api/sessions", tags=["sessions"])
logger = get_logger(__name__)


def _session_scope_mode(session: ChatSession) -> str:
    return getattr(session, "scope_mode", None) or "scoped"


def _enforce_session_access(session: ChatSession, current_user: dict) -> None:
    if _session_scope_mode(session) == "all_authorized":
        if session.user_id != current_user["id"]:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
        if not current_user.get("tenant_ids"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized workspaces available for generic chat",
            )
        return
    if session.tenant_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _validate_task_for_session(
    db: Session, task_id: int, tenant_id: int | None, project_id: int | None
) -> None:
    """A task may back a session only inside the same tenant and (when set) the same project."""
    if tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="task_id requires a scoped session with a tenant",
        )
    task = db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == tenant_id))
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.project_id is not None and project_id is not None and task.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="task_id belongs to a different project",
        )


def _message_to_out(msg: ChatMessageDB, reply_count: int = 0) -> ChatMessageOut:
    citations: list[Citation] = []
    if msg.citations_json:
        try:
            raw = json.loads(msg.citations_json)
            citations = [Citation.model_validate(c) for c in raw if isinstance(c, dict)]
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    agent_steps: list[dict] = []
    verification: dict | None = None
    agent_mode: str | None = None
    mode_summary: dict | None = None
    context_graph_used = False
    context_graph_result_count = 0
    context_graph_root_causes: list[str] = []
    context_graph_actions: list[str] = []
    answer_revised = False
    if msg.agent_trace_json:
        try:
            trace = json.loads(msg.agent_trace_json)
            if isinstance(trace, dict):
                if isinstance(trace.get("agent_mode"), str):
                    agent_mode = trace["agent_mode"]
                if isinstance(trace.get("mode_summary"), dict):
                    mode_summary = trace["mode_summary"]
                if isinstance(trace.get("agent_steps"), list):
                    agent_steps = [step for step in trace["agent_steps"] if isinstance(step, dict)]
                if isinstance(trace.get("verification"), dict):
                    verification = trace["verification"]
                context_graph_used = bool(trace.get("context_graph_used"))
                context_graph_result_count = int(trace.get("context_graph_result_count") or 0)
                context_graph_root_causes = _string_list(trace.get("context_graph_root_causes"))
                context_graph_actions = _string_list(trace.get("context_graph_actions"))
                answer_revised = trace.get("answer_revised") is True
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return ChatMessageOut(
        id=msg.id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        created_at=msg.created_at,
        parent_message_id=msg.parent_message_id,
        reply_count=reply_count,
        attachments=msg.attachments,
        citations=citations,
        confidence=msg.confidence,
        model_id=msg.model_id,
        agent_mode=agent_mode,
        mode_summary=mode_summary,
        agent_steps=agent_steps,
        verification=verification,
        context_graph_used=context_graph_used,
        context_graph_result_count=context_graph_result_count,
        context_graph_root_causes=context_graph_root_causes,
        context_graph_actions=context_graph_actions,
        answer_revised=answer_revised,
        status=msg.status or "completed",  # type: ignore[arg-type]
        run_id=msg.run_id,
    )


def _expire_stale_streaming(db: Session, session_id: int) -> None:
    """Rows still "streaming" past CHAT_RUN_STALE_SECONDS lost their stream; read them as interrupted."""
    cutoff = utc_now_naive() - timedelta(seconds=get_settings().chat_run_stale_seconds)
    result = db.execute(
        update(ChatMessageDB)
        .where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.status == "streaming",
            ChatMessageDB.created_at < cutoff,
        )
        .values(status="interrupted")
    )
    if result.rowcount:
        db.commit()
        logger.info("chat_stale_runs_interrupted", session_id=session_id, count=result.rowcount)


@router.post("", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: CreateChatSessionRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    if payload.scope_mode == "all_authorized":
        if not current_user.get("tenant_ids"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized workspaces available for generic chat",
            )
        session = ChatSession(
            user_id=current_user["id"],
            scope_mode="all_authorized",
            tenant_id=None,
            project_id=None,
            title=payload.title or "Generic Chat",
        )
    else:
        assert payload.tenant_id is not None
        enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])
        _validate_project_belongs_to_tenant(db, payload.tenant_id, payload.project_id)
        if payload.task_id is not None:
            _validate_task_for_session(db, payload.task_id, payload.tenant_id, payload.project_id)
        session = ChatSession(
            user_id=current_user["id"],
            scope_mode="scoped",
            tenant_id=payload.tenant_id,
            project_id=payload.project_id,
            task_id=payload.task_id,
            title=payload.title,
        )

    db.add(session)
    db.commit()
    db.refresh(session)

    logger.info(
        "chat_session_created",
        session_id=session.id,
        tenant_id=session.tenant_id,
        scope_mode=_session_scope_mode(session),
    )
    return ChatSessionOut.model_validate(session)


@router.get("", response_model=list[ChatSessionOut])
def list_sessions(
    tenant_id: int | None = None,
    project_id: int | None = None,
    scope_mode: str | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatSessionOut]:
    query = select(ChatSession).where(ChatSession.user_id == current_user["id"])

    resolved_mode = scope_mode or ("all_authorized" if tenant_id is None else "scoped")
    if resolved_mode == "all_authorized":
        query = query.where(ChatSession.scope_mode == "all_authorized")
    else:
        if tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="tenant_id is required when listing scoped sessions",
            )
        enforce_tenant_access(tenant_id, current_user["tenant_ids"])
        query = query.where(
            ChatSession.tenant_id == tenant_id,
            ChatSession.scope_mode == "scoped",
        )
        if project_id is not None:
            query = query.where(ChatSession.project_id == project_id)

    query = query.order_by(ChatSession.updated_at.desc())
    sessions = db.scalars(query).all()
    return [ChatSessionOut.model_validate(s) for s in sessions]


@router.get("/{session_id}", response_model=ChatSessionDetailOut)
def get_session(
    session_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionDetailOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    _enforce_session_access(session, current_user)
    _expire_stale_streaming(db, session_id)

    reply_alias = orm.aliased(ChatMessageDB)
    reply_count_subq = (
        select(func.count(reply_alias.id))
        .where(reply_alias.parent_message_id == ChatMessageDB.id)
        .correlate(ChatMessageDB)
        .scalar_subquery()
        .label("reply_count")
    )

    messages_query = (
        select(ChatMessageDB, reply_count_subq)
        .where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.parent_message_id.is_(None),
        )
        .order_by(ChatMessageDB.created_at)
    )

    messages_with_counts = db.execute(messages_query).all()

    message_outs = []
    for msg, count in messages_with_counts:
        message_outs.append(_message_to_out(msg, reply_count=count or 0))

    session_out = ChatSessionDetailOut.model_validate(session)
    session_out.messages = message_outs

    return session_out


@router.get("/{session_id}/messages", response_model=ChatMessagesPageOut)
def list_session_messages(
    session_id: int,
    limit: int = Query(default=50, ge=1),
    before_id: int | None = None,
    parent_message_id: int | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatMessagesPageOut:
    """Return a chronological page of session messages using an ID cursor."""
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    _enforce_session_access(session, current_user)
    _expire_stale_streaming(db, session_id)

    if before_id is not None:
        cursor_message = db.scalar(
            select(ChatMessageDB).where(
                ChatMessageDB.id == before_id,
                ChatMessageDB.session_id == session_id,
            )
        )
        if not cursor_message:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    effective_limit = min(limit, 100)
    reply_alias = orm.aliased(ChatMessageDB)
    reply_count_subq = (
        select(func.count(reply_alias.id))
        .where(reply_alias.parent_message_id == ChatMessageDB.id)
        .correlate(ChatMessageDB)
        .scalar_subquery()
        .label("reply_count")
    )
    filters = [ChatMessageDB.session_id == session_id]
    if parent_message_id is None:
        filters.append(ChatMessageDB.parent_message_id.is_(None))
    else:
        filters.append(ChatMessageDB.parent_message_id == parent_message_id)
    if before_id is not None:
        filters.append(ChatMessageDB.id < before_id)

    rows = db.execute(
        select(ChatMessageDB, reply_count_subq)
        .where(*filters)
        .order_by(ChatMessageDB.created_at.desc(), ChatMessageDB.id.desc())
        .limit(effective_limit + 1)
    ).all()
    has_more = len(rows) > effective_limit
    page_rows = rows[:effective_limit]
    page_rows.reverse()
    messages = [_message_to_out(message, reply_count=count or 0) for message, count in page_rows]

    return ChatMessagesPageOut(
        messages=messages,
        has_more=has_more,
        next_before_id=messages[0].id if has_more and messages else None,
    )


@router.patch("/{session_id}", response_model=ChatSessionOut)
def update_session(
    session_id: int,
    payload: UpdateChatSessionRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    _enforce_session_access(session, current_user)

    if payload.title is not None:
        session.title = payload.title

    if payload.is_resolved is not None:
        if _session_scope_mode(session) == "all_authorized" and payload.is_resolved:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Generic chat sessions cannot be resolved into memory without a destination scope",
            )
        session.is_resolved = payload.is_resolved

    task_id_set = "task_id" in payload.model_fields_set
    if task_id_set:
        if payload.task_id is None:
            session.task_id = None
        else:
            if _session_scope_mode(session) == "all_authorized":
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Generic chat sessions cannot be assigned to a task",
                )
            _validate_task_for_session(db, payload.task_id, session.tenant_id, session.project_id)
            session.task_id = payload.task_id

    if payload.title is None and payload.is_resolved is None and not task_id_set:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided to update")

    session.updated_at = utc_now_naive()
    db.commit()
    db.refresh(session)

    logger.info("chat_session_updated", session_id=session_id)
    return ChatSessionOut.model_validate(session)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    _enforce_session_access(session, current_user)

    db.delete(session)
    db.commit()
    logger.info("chat_session_deleted", session_id=session_id)


@router.get("/{session_id}/messages/{message_id}/thread", response_model=ThreadOut)
def get_thread(
    session_id: int,
    message_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ThreadOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    _enforce_session_access(session, current_user)

    parent_message = db.scalar(
        select(ChatMessageDB).where(
            ChatMessageDB.id == message_id,
            ChatMessageDB.session_id == session_id,
        )
    )
    if not parent_message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    replies = db.scalars(
        select(ChatMessageDB)
        .where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.parent_message_id == message_id,
        )
        .order_by(ChatMessageDB.created_at)
    ).all()

    return ThreadOut(
        parent_message=_message_to_out(parent_message),
        replies=[_message_to_out(reply) for reply in replies],
    )
