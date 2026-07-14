"""End-to-end integration tests for Knowledge Graph pipeline."""

from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.background.tasks.kg import process_kg_extraction_sync
from app.kg.search import search_chunks_via_graph
from app.models.db import KgEntity, KgEntityChunk, KgRelation


@pytest.fixture
def kg_test_chunks() -> list[dict]:
    """Chunks that would come from Qdrant scroll."""
    return [
        {
            "id": "chunk-1",
            "payload": {
                "chunk_text": "The Payment Gateway handles refunds via the Refund API. OAuth2 authentication is required.",
                "tenant_id": "1",
                "project_id": "1",
            },
        },
    ]


@pytest.fixture
def kg_test_entities() -> tuple[list[dict], list[dict]]:
    """(entities, relations) for mock extraction."""
    entities = [
        {"name": "Payment Gateway", "type": "PRODUCT"},
        {"name": "Refund API", "type": "CONCEPT"},
    ]
    relations = [
        {"subject": "Payment Gateway", "predicate": "RELATED_TO", "object": "Refund API"},
    ]
    return entities, relations


@patch("app.background.tasks.kg.extract_entities_and_relations")
@patch("app.background.tasks.kg.search_chunks_by_source")
def test_kg_pipeline_stores_entities(
    mock_search_chunks_by_source,
    mock_extract,
    test_engine,
    db_session,
    kg_test_chunks,
    kg_test_entities,
):
    """KG extraction stores entities, relations, and entity-chunk links."""
    entities, relations = kg_test_entities
    mock_search_chunks_by_source.return_value = kg_test_chunks
    mock_extract.return_value = (entities, relations)

    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    with patch("app.kg.store.SessionLocal", TestingSession):
        result = process_kg_extraction_sync(
            tenant_id=1,
            project_id=1,
            source_name="kg_test_doc.md",
            source_type="document",
        )

    assert result["status"] == "completed"
    assert result["chunks_processed"] == 1
    assert result["entities_created"] >= 1
    assert result["relations_created"] >= 1

    kg_entities = db_session.scalars(select(KgEntity).where(KgEntity.tenant_id == 1)).all()
    assert len(kg_entities) >= 2
    names = {e.name for e in kg_entities}
    assert "Payment Gateway" in names
    assert "Refund API" in names

    kg_relations = db_session.scalars(select(KgRelation).where(KgRelation.tenant_id == 1)).all()
    assert len(kg_relations) >= 1
    assert kg_relations[0].relation_type == "RELATED_TO"

    kg_chunks = db_session.scalars(select(KgEntityChunk).where(KgEntityChunk.tenant_id == 1)).all()
    assert len(kg_chunks) >= 2
    assert kg_chunks[0].chunk_id == "chunk-1"
    assert kg_chunks[0].source_name == "kg_test_doc.md"


@patch("app.kg.search._fetch_chunks_by_ids")
@patch("app.kg.search.extract_query_entities")
def test_search_chunks_via_graph_returns_chunks(
    mock_extract_query_entities,
    mock_fetch_chunks,
    test_engine,
    db_session,
):
    """Graph search returns chunks linked to query entities."""
    from app.kg.store import upsert_kg_from_extraction

    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    with patch("app.kg.search.SessionLocal", TestingSession):
        upsert_kg_from_extraction(
            tenant_id=1,
            project_id=1,
            source_name="kg_test_doc.md",
            source_type="document",
            chunk_id="chunk-1",
            entities=[{"name": "Payment Gateway", "type": "PRODUCT"}],
            relations=[],
            db=db_session,
        )
        db_session.commit()

    mock_extract_query_entities.return_value = ["Payment Gateway"]
    mock_fetch_chunks.return_value = [
        {"score": 0.8, "id": "chunk-1", "payload": {"chunk_text": "Payment Gateway handles refunds."}},
    ]

    with patch("app.kg.search.SessionLocal", TestingSession):
        chunks = search_chunks_via_graph(
            query="How does Payment Gateway handle refunds?",
            tenant_id=1,
            project_id=1,
            limit=8,
        )

    assert len(chunks) >= 1
    assert chunks[0]["id"] == "chunk-1"
    mock_extract_query_entities.assert_called_once()
    mock_fetch_chunks.assert_called_once()
