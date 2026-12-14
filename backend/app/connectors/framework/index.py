"""Index stage: hash-skip against the delta ledger, embed changed documents, record the ledger.

Tenant and project always come from the connector instance row, never from the document.
One ledger SELECT per batch; per-document ingest errors become failures; a batch where every
attempted document fails raises so the attempt fails and its staged cursor is dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.delta import compute_hash
from app.connectors.framework.models import ConnectorDocument, ConnectorFailure
from app.ingestion.text import ingest_text_content
from app.logging import get_logger
from app.models.db import ConnectorInstance, ConnectorSyncItem
from app.timeutil import utc_now_naive

logger = get_logger(__name__)


@dataclass
class IndexOutcome:
    indexed: int = 0
    skipped: int = 0
    failures: list[ConnectorFailure] = field(default_factory=list)


def _dedupe(documents: list[ConnectorDocument]) -> list[ConnectorDocument]:
    latest: dict[tuple[str, str], ConnectorDocument] = {}
    for document in documents:
        latest[(document.source_name, document.source_type)] = document
    return list(latest.values())


def index_documents(db: Session, instance: ConnectorInstance, documents: list[ConnectorDocument]) -> IndexOutcome:
    outcome = IndexOutcome()
    documents = _dedupe(documents)
    tracked_names = {d.source_name for d in documents if d.ledger}
    ledger: dict[tuple[str, str], ConnectorSyncItem] = {}
    if tracked_names:
        rows = db.scalars(
            select(ConnectorSyncItem).where(
                ConnectorSyncItem.connector_instance_id == instance.id,
                ConnectorSyncItem.source_name.in_(tracked_names),
            )
        ).all()
        ledger = {(row.source_name, row.source_type): row for row in rows}

    attempted = 0
    last_error: Exception | None = None
    for document in documents:
        now = utc_now_naive()
        row = ledger.get((document.source_name, document.source_type)) if document.ledger else None
        has_text = bool(document.text and document.text.strip())
        content_hash = compute_hash(document.text) if has_text else None

        if not has_text or (row is not None and row.content_hash == content_hash):
            if row is not None:
                row.last_seen_at = document.seen_at or now
                if document.updated_at is not None:
                    row.external_updated_at = document.updated_at
            outcome.skipped += 1
            continue

        metadata = dict(document.metadata)
        metadata.setdefault("provider", instance.connector_id)
        metadata.setdefault("connector_instance_id", instance.id)
        attempted += 1
        try:
            outcome.indexed += ingest_text_content(
                tenant_id=instance.tenant_id,
                project_id=instance.project_id or 0,
                source_name=document.source_name,
                text=document.text,
                source_type=document.source_type,
                source_url=document.source_url,
                extra_metadata=metadata,
                source_updated_at=document.updated_at,
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "connector_document_index_failed",
                connector_instance_id=instance.id,
                source_name=document.source_name,
                error=str(exc)[:200],
            )
            outcome.failures.append(
                ConnectorFailure(source_name=document.source_name, message=f"index failed: {exc}"[:1024])
            )
            continue

        if not document.ledger:
            continue
        if row is None:
            row = ConnectorSyncItem(
                connector_instance_id=instance.id,
                source_name=document.source_name,
                source_type=document.source_type,
            )
            db.add(row)
            ledger[(document.source_name, document.source_type)] = row
        row.content_hash = content_hash
        row.external_updated_at = document.updated_at
        row.last_seen_at = document.seen_at or now

    if last_error is not None and attempted == len(outcome.failures):
        db.rollback()
        raise last_error
    db.commit()
    return outcome
