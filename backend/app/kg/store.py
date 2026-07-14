"""Knowledge graph storage: upsert entities, relations, and entity-chunk links."""

from sqlalchemy import and_, delete, select
from sqlalchemy.orm import Session

from app.logging import get_logger
from app.models.db import KgEntity, KgEntityChunk, KgRelation, SessionLocal


logger = get_logger(__name__)


def delete_kg_by_source(
    *,
    tenant_id: int,
    source_name: str,
    source_type: str,
    project_id: int | None = None,
    db: Session | None = None,
) -> None:
    """Delete KG relations and entity-chunk links for a source. Call before re-extraction."""
    own_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        rel_conds = [
            KgRelation.tenant_id == tenant_id,
            KgRelation.source_name == source_name,
            KgRelation.source_type == source_type,
        ]
        rel_conds.append(KgRelation.project_id == project_id if project_id is not None else KgRelation.project_id.is_(None))
        db.execute(delete(KgRelation).where(and_(*rel_conds)))

        ec_conds = [
            KgEntityChunk.tenant_id == tenant_id,
            KgEntityChunk.source_name == source_name,
            KgEntityChunk.source_type == source_type,
        ]
        ec_conds.append(KgEntityChunk.project_id == project_id if project_id is not None else KgEntityChunk.project_id.is_(None))
        db.execute(delete(KgEntityChunk).where(and_(*ec_conds)))
        db.commit()
        logger.info("kg_deleted_by_source", tenant_id=tenant_id, source_name=source_name, source_type=source_type)
    except Exception:
        db.rollback()
        raise
    finally:
        if own_session:
            db.close()


def upsert_kg_from_extraction(
    *,
    tenant_id: int,
    project_id: int | None,
    source_name: str,
    source_type: str,
    chunk_id: str,
    entities: list[dict],
    relations: list[dict],
    db: Session | None = None,
) -> tuple[int, int]:
    """Upsert extracted entities and relations for a single chunk.

    Returns (entities_created, relations_created).
    """
    own_session = db is None
    if db is None:
        db = SessionLocal()

    try:
        name_to_id: dict[str, int] = {}
        entities_created = 0
        relations_created = 0

        for e in entities:
            name = (e.get("name") or "").strip()
            etype = (e.get("type") or "").strip().upper()
            if not name or not etype:
                continue

            key = f"{name}::{etype}"
            if key in name_to_id:
                entity_id = name_to_id[key]
            else:
                existing = db.scalar(
                    select(KgEntity.id).where(
                        KgEntity.tenant_id == tenant_id,
                        KgEntity.project_id == project_id if project_id is not None else KgEntity.project_id.is_(None),
                        KgEntity.name == name,
                        KgEntity.type == etype,
                    )
                )
                if existing:
                    entity_id = existing
                else:
                    entity = KgEntity(
                        tenant_id=tenant_id,
                        project_id=project_id,
                        name=name,
                        type=etype,
                    )
                    db.add(entity)
                    db.flush()
                    entity_id = entity.id
                    entities_created += 1
                name_to_id[key] = entity_id

            ec = KgEntityChunk(
                entity_id=entity_id,
                chunk_id=chunk_id,
                source_name=source_name,
                source_type=source_type,
                tenant_id=tenant_id,
                project_id=project_id,
            )
            db.add(ec)

        name_to_id_flat: dict[str, int] = {}
        for key, eid in name_to_id.items():
            name = key.split("::", 1)[0]
            name_to_id_flat[name] = eid

        for r in relations:
            subj = (r.get("subject") or "").strip()
            obj = (r.get("object") or "").strip()
            pred = (r.get("predicate") or "").strip().upper().replace(" ", "_")
            if not subj or not obj or not pred:
                continue

            subj_id = name_to_id_flat.get(subj)
            obj_id = name_to_id_flat.get(obj)
            if subj_id is None or obj_id is None:
                continue

            rel = KgRelation(
                source_entity_id=subj_id,
                target_entity_id=obj_id,
                relation_type=pred,
                source_chunk_id=chunk_id,
                source_name=source_name,
                source_type=source_type,
                tenant_id=tenant_id,
                project_id=project_id,
            )
            db.add(rel)
            relations_created += 1

        db.commit()
        logger.info(
            "kg_upsert_done",
            tenant_id=tenant_id,
            source_name=source_name,
            entities=entities_created,
            relations=relations_created,
        )
        return entities_created, relations_created
    except Exception:
        db.rollback()
        raise
    finally:
        if own_session:
            db.close()
