from sqlalchemy import select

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
            .where(ChatMessageDB.session_id == session_id)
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
