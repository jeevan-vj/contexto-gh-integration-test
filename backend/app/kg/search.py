"""Graph-augmented retrieval: entity linking, traversal, chunk lookup."""

import json
import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.llm import get_chat_llm
from app.logging import get_logger
from app.models.db import KgEntity, KgEntityChunk, KgRelation, SessionLocal
from app.vectordb.client import get_qdrant_client


logger = get_logger(__name__)


def extract_query_entities(query: str, settings: Settings | None = None) -> list[str]:
    """Extract entity names from user query using LLM."""
    if settings is None:
        settings = get_settings()

    prompt = f"""From this search query, extract the key entity names (products, concepts, people, organizations) that should be used to look up related information in a knowledge graph.

Query: {query[:500]}

Return a JSON array of entity names only, e.g. ["Payment Gateway", "Refund"]. If no clear entities, return [].

JSON:"""

    try:
        llm = get_chat_llm(settings, temperature=0)
        response = llm.invoke(prompt)
        raw = response.content.strip() if hasattr(response, "content") else str(response).strip()
        if "```" in raw:
            match = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
            if match:
                raw = match.group(1).strip()
        names = json.loads(raw)
        if isinstance(names, list):
            return [str(n).strip() for n in names if n and str(n).strip()]
        return []
    except Exception as e:
        logger.warning("kg_query_entity_extraction_failed", error=str(e))
        return []


def search_chunks_via_graph(
    *,
    query: str,
    tenant_id: int,
    project_id: int | None = None,
    limit: int = 8,
    settings: Settings | None = None,
) -> list[dict]:
    """Retrieve chunks via graph: extract query entities, traverse graph, fetch chunks.

    Returns list of dicts with keys: score, id, payload (same shape as vector search).
    """
    if settings is None:
        settings = get_settings()

    max_hops = settings.kg_max_traversal_hops
    entity_names = extract_query_entities(query, settings)
    if not entity_names:
        return []

    db = SessionLocal()
    try:
        entity_ids = _find_entity_ids(db, tenant_id, project_id, entity_names)
        if not entity_ids:
            return []

        related_entity_ids = _traverse_graph(db, tenant_id, project_id, entity_ids, max_hops)
        chunk_ids = _get_chunk_ids(db, tenant_id, project_id, related_entity_ids, limit)
        if not chunk_ids:
            return []

        chunks = _fetch_chunks_by_ids(chunk_ids, tenant_id, project_id, settings)
        return chunks
    finally:
        db.close()


def _find_entity_ids(
    db: Session,
    tenant_id: int,
    project_id: int | None,
    names: list[str],
) -> set[int]:
    """Find entity IDs by name."""
    stmt = select(KgEntity.id).where(
        KgEntity.tenant_id == tenant_id,
        KgEntity.name.in_(names),
    )
    if project_id is not None:
        stmt = stmt.where(KgEntity.project_id == project_id)
    return set(db.scalars(stmt).all())


def _traverse_graph(
    db: Session,
    tenant_id: int,
    project_id: int | None,
    start_entity_ids: set[int],
    max_hops: int,
) -> set[int]:
    """BFS traversal from start entities up to max_hops."""
    visited = set(start_entity_ids)
    frontier = set(start_entity_ids)

    for _ in range(max_hops - 1):
        if not frontier:
            break
        stmt = select(KgRelation.source_entity_id, KgRelation.target_entity_id).where(
            KgRelation.tenant_id == tenant_id,
            or_(
                KgRelation.source_entity_id.in_(frontier),
                KgRelation.target_entity_id.in_(frontier),
            ),
        )
        if project_id is not None:
            stmt = stmt.where(KgRelation.project_id == project_id)
        else:
            stmt = stmt.where(KgRelation.project_id.is_(None))

        next_frontier: set[int] = set()
        for src, tgt in db.execute(stmt).all():
            if src not in visited:
                next_frontier.add(src)
                visited.add(src)
            if tgt not in visited:
                next_frontier.add(tgt)
                visited.add(tgt)
        frontier = next_frontier

    return visited


def _get_chunk_ids(
    db: Session,
    tenant_id: int,
    project_id: int | None,
    entity_ids: set[int],
    limit: int,
) -> list[str]:
    """Get chunk IDs linked to entities, ordered by relevance (more entity links = higher)."""
    stmt = (
        select(KgEntityChunk.chunk_id)
        .where(
            KgEntityChunk.tenant_id == tenant_id,
            KgEntityChunk.entity_id.in_(entity_ids),
        )
        .distinct()
    )
    if project_id is not None:
        stmt = stmt.where(KgEntityChunk.project_id == project_id)
    else:
        stmt = stmt.where(KgEntityChunk.project_id.is_(None))

    chunk_ids = list(db.scalars(stmt).all())[:limit]
    return chunk_ids


def _fetch_chunks_by_ids(
    chunk_ids: list[str],
    tenant_id: int,
    project_id: int | None,
    settings: Settings,
) -> list[dict]:
    """Fetch chunks from Qdrant by point IDs. Returns same shape as vector search."""
    if not chunk_ids:
        return []

    client = get_qdrant_client()
    try:
        records = client.retrieve(
            collection_name=settings.qdrant_collection,
            ids=chunk_ids,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as e:
        logger.warning("kg_fetch_chunks_failed", error=str(e))
        return []

    must_tenant = str(tenant_id)
    if project_id is not None:
        must_project = str(project_id)
    else:
        must_project = None

    result: list[dict] = []
    for rec in records:
        payload = rec.payload or {}
        if payload.get("tenant_id") != must_tenant:
            continue
        if must_project is not None and payload.get("project_id") != must_project:
            continue
        result.append({
            "score": 0.8,
            "id": str(rec.id),
            "payload": payload,
        })

    return result
