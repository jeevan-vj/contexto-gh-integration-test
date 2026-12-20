import threading

from sqlalchemy import or_, select

from app.config import get_settings
from app.ingestion.common import upsert_chunks
from app.llm import get_chat_llm
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, SessionLocal

logger = get_logger(__name__)


def _build_transcript(messages: list[ChatMessageDB]) -> str:
    lines: list[str] = []
    for message in messages:
        role = "User" if message.role == "user" else "Assistant"
        lines.append(f"{role}: {message.content}")
    return "\n".join(lines)


def vectorize_resolved_chat(session_id: int, tenant_id: int) -> None:
    """Summarize a resolved chat session and ingest it as semantic memory."""
    with SessionLocal() as db:
        session = db.scalar(select(ChatSession).where(ChatSession.id == session_id))
        if not session:
            logger.warning("resolved_chat_session_missing", session_id=session_id)
            return

        messages = db.scalars(
            select(ChatMessageDB)
            .where(
                ChatMessageDB.session_id == session_id,
                or_(ChatMessageDB.role == "user", ChatMessageDB.status == "completed"),
            )
            .order_by(ChatMessageDB.created_at)
        ).all()
        if not messages:
            logger.warning("resolved_chat_empty", session_id=session_id)
            return

        transcript = _build_transcript(messages)
        settings = get_settings()
        llm = get_chat_llm(settings, temperature=0.0)
        prompt = f"""Summarize this resolved support chat for retrieval memory.
Return plain text with these sections:
Problem:
Resolution:
Key Details:

Keep it under 220 words and include concrete steps or issue codes when available.

Transcript:
{transcript}
"""

        try:
            response = llm.invoke(prompt)
            summary_text = response.content if isinstance(response.content, str) else str(response.content)
        except Exception as exc:
            logger.error("resolved_chat_summary_failed", session_id=session_id, error=str(exc))
            return

        source_name = f"resolved_chat_{session_id}"
        source_url = f"/api/sessions/{session_id}"
        upserted_count = upsert_chunks(
            tenant_id=tenant_id,
            project_id=session.project_id or 0,
            source_type="resolved_chat",
            source_name=source_name,
            source_url=source_url,
            chunks=[
                {
                    "text": summary_text.strip(),
                    "metadata": {
                        "session_id": session_id,
                        "session_title": session.title,
                        "message_count": len(messages),
                    },
                }
            ],
        )

        session.in_memory = upserted_count > 0
        db.commit()
        logger.info("resolved_chat_vectorized", session_id=session_id, upserted_count=upserted_count)


_CONVERSATION_MEMORY_PROMPT = """Summarize this ongoing work conversation for task memory.
Return plain text with these sections:
Problem:
Progress:
Key Details:

Keep it under 220 words. Capture decisions, what was tried, and any concrete codes, commands or file names.

Transcript:
{transcript}
"""


def vectorize_conversation_memory(session_id: int, tenant_id: int) -> None:
    """Summarize a task-scoped session and index it as automatic conversation memory (ADR-0007).

    Writes one ``conversation_memory`` chunk per session, keyed by ``task_id``. The versioned
    upsert reuses a stable source_name per session, so repeated calls replace the prior chunk.
    No-op when the session is not task-scoped.
    """
    with SessionLocal() as db:
        session = db.scalar(select(ChatSession).where(ChatSession.id == session_id))
        if session is None:
            logger.warning("conversation_memory_session_missing", session_id=session_id)
            return
        if session.task_id is None:
            # Only task-scoped sessions produce automatic memory.
            return
        if (session.scope_mode or "scoped") != "scoped" or session.tenant_id is None:
            return
        if int(session.tenant_id) != int(tenant_id):
            logger.warning(
                "conversation_memory_tenant_mismatch",
                session_id=session_id,
                session_tenant_id=session.tenant_id,
                requested_tenant_id=tenant_id,
            )
            return

        task_id = int(session.task_id)
        messages = db.scalars(
            select(ChatMessageDB)
            .where(
                ChatMessageDB.session_id == session_id,
                or_(ChatMessageDB.role == "user", ChatMessageDB.status == "completed"),
            )
            .order_by(ChatMessageDB.created_at)
        ).all()
        if not messages:
            return

        transcript = _build_transcript(messages)
        settings = get_settings()
        llm = get_chat_llm(settings, temperature=0.0)
        try:
            response = llm.invoke(_CONVERSATION_MEMORY_PROMPT.format(transcript=transcript))
            summary_text = response.content if isinstance(response.content, str) else str(response.content)
        except Exception as exc:
            logger.error("conversation_memory_summary_failed", session_id=session_id, error=str(exc))
            return

        upserted_count = upsert_chunks(
            tenant_id=int(session.tenant_id),
            project_id=session.project_id or 0,
            source_type="conversation_memory",
            source_name=f"conversation_memory_{session_id}",
            source_url=f"/api/sessions/{session_id}",
            chunks=[
                {
                    "text": summary_text.strip(),
                    "metadata": {
                        "task_id": task_id,
                        "session_id": session_id,
                        "session_title": session.title,
                        "project_id": session.project_id,
                        "message_count": len(messages),
                    },
                }
            ],
        )
        logger.info(
            "conversation_memory_vectorized",
            session_id=session_id,
            task_id=task_id,
            upserted_count=upserted_count,
        )


def enqueue_conversation_memory(session_id: int, tenant_id: int) -> None:
    """Run conversation-memory indexing off the request path in a daemon thread.

    Summarization calls an LLM, so it must not block turn finalization. Failures are logged and
    swallowed; a missed memory write never breaks the chat turn.
    """

    def _run() -> None:
        try:
            vectorize_conversation_memory(session_id, tenant_id)
        except Exception as exc:  # pragma: no cover - defensive, worker-side logging only
            logger.error("conversation_memory_enqueue_failed", session_id=session_id, error=str(exc))

    threading.Thread(target=_run, name=f"conv-mem-{session_id}", daemon=True).start()
