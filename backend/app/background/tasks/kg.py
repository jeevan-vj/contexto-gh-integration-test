"""Celery tasks for knowledge graph extraction."""

from celery import shared_task

from app.config import get_settings
from app.kg.extract import extract_entities_and_relations
from app.kg.store import delete_kg_by_source, upsert_kg_from_extraction
from app.logging import get_logger
from app.vectordb.search import search_chunks_by_source

logger = get_logger(__name__)


def process_kg_extraction_sync(
    *,
    tenant_id: int,
    project_id: int | None,
    source_name: str,
    source_type: str,
) -> dict:
    """Synchronous KG extraction. Used by Celery task and BackgroundTasks fallback."""
    settings = get_settings()
    max_chunks = settings.kg_extract_max_chunks_per_source

    chunks = search_chunks_by_source(
        tenant_id=tenant_id,
        source_name=source_name,
        source_type=source_type,
        project_id=project_id,
        limit=max_chunks * 2,
    )
    chunks = chunks[:max_chunks]

    if not chunks:
        logger.info("kg_extraction_skipped_no_chunks", tenant_id=tenant_id, source_name=source_name)
        return {"status": "skipped", "reason": "no chunks", "chunks_processed": 0}

    delete_kg_by_source(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type=source_type,
    )

    total_entities = 0
    total_relations = 0
    for item in chunks:
        chunk_id = item["id"]
        payload = item.get("payload", {})
        text = payload.get("chunk_text", "")
        if not text.strip():
            continue

        entities, relations = extract_entities_and_relations(text, settings)
        if not entities and not relations:
            continue

        e_created, r_created = upsert_kg_from_extraction(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            chunk_id=chunk_id,
            entities=entities,
            relations=relations,
        )
        total_entities += e_created
        total_relations += r_created

    logger.info(
        "kg_extraction_complete",
        tenant_id=tenant_id,
        source_name=source_name,
        chunks_processed=len(chunks),
        entities=total_entities,
        relations=total_relations,
    )
    return {
        "status": "completed",
        "chunks_processed": len(chunks),
        "entities_created": total_entities,
        "relations_created": total_relations,
    }


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=3,
    acks_late=True,
    expires=3600,
)
def process_kg_extraction(
    self,
    tenant_id: int,
    project_id: int | None,
    source_name: str,
    source_type: str,
) -> dict:
    """Celery task: extract entities/relations from chunks and upsert into KG."""
    return process_kg_extraction_sync(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type=source_type,
    )
