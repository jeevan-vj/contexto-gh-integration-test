"""Versioned vector replacement and index fingerprint tests."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from app.indexing.fingerprint import compute_index_fingerprint, stable_chunk_point_id
from app.indexing.versioned_upsert import delete_stale_source_revisions, upsert_chunks_versioned


def test_stable_chunk_point_id_is_deterministic():
    first = stable_chunk_point_id(
        tenant_id=1,
        project_id=2,
        source_type="sharepoint_document",
        source_name="site/drive/item",
        chunk_index=0,
    )
    second = stable_chunk_point_id(
        tenant_id=1,
        project_id=2,
        source_type="sharepoint_document",
        source_name="site/drive/item",
        chunk_index=0,
    )
    assert first == second


def test_index_fingerprint_changes_with_chunk_config(monkeypatch):
    from app.config import Settings

    base = Settings(rag_chunk_size=900)
    changed = Settings(rag_chunk_size=1200)
    assert compute_index_fingerprint(base) != compute_index_fingerprint(changed)


@patch("app.indexing.versioned_upsert.update_tenant_index_metadata")
@patch("app.indexing.versioned_upsert.get_qdrant_client")
@patch("app.indexing.versioned_upsert.get_embeddings")
def test_upsert_chunks_versioned_deletes_stale_revision(mock_embed, mock_client, _meta):
    mock_embed.return_value.embed_documents.return_value = [[0.1, 0.2]]
    qdrant = MagicMock()
    mock_client.return_value = qdrant

    count = upsert_chunks_versioned(
        tenant_id=1,
        project_id=1,
        source_type="sharepoint_page",
        source_name="site/pages/1",
        source_url="https://example",
        chunks=[{"text": "hello", "metadata": {}}],
    )
    assert count == 1
    qdrant.upsert.assert_called_once()
    qdrant.delete.assert_called_once()


@patch("app.indexing.versioned_upsert.get_qdrant_client")
def test_delete_stale_source_revisions(mock_client):
    qdrant = MagicMock()
    mock_client.return_value = qdrant
    delete_stale_source_revisions(
        tenant_id=1,
        project_id=1,
        source_name="x",
        source_type="teams_thread",
        active_revision="rev-a",
    )
    qdrant.delete.assert_called_once()
    call_kwargs = qdrant.delete.call_args.kwargs
    assert call_kwargs["collection_name"]


@patch("app.indexing.versioned_upsert.logger")
@patch("app.indexing.versioned_upsert.get_qdrant_client")
def test_delete_stale_source_revisions_logs_failure(mock_client, mock_logger):
    qdrant = MagicMock()
    qdrant.delete.side_effect = RuntimeError("qdrant down")
    mock_client.return_value = qdrant

    with pytest.raises(RuntimeError, match="qdrant down"):
        delete_stale_source_revisions(
            tenant_id=9,
            project_id=3,
            source_name="site/drive/item",
            source_type="sharepoint_document",
            active_revision="rev-b",
        )

    mock_logger.error.assert_called_once()
    assert mock_logger.error.call_args.args[0] == "stale_revision_delete_failed"
    assert mock_logger.error.call_args.kwargs["tenant_id"] == 9
    assert mock_logger.error.call_args.kwargs["project_id"] == 3
    assert mock_logger.error.call_args.kwargs["source_name"] == "site/drive/item"


@patch("app.indexing.versioned_upsert.update_tenant_index_metadata")
@patch("app.indexing.versioned_upsert.get_qdrant_client")
@patch("app.indexing.versioned_upsert.get_embeddings")
def test_upsert_chunks_versioned_includes_source_updated_at(mock_embed, mock_client, _meta):
    mock_embed.return_value.embed_documents.return_value = [[0.1, 0.2]]
    qdrant = MagicMock()
    mock_client.return_value = qdrant
    updated = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)

    upsert_chunks_versioned(
        tenant_id=1,
        project_id=1,
        source_type="sharepoint_document",
        source_name="site/drive/item-1",
        source_url="https://example/doc",
        chunks=[{"text": "body", "metadata": {}}],
        source_updated_at=updated,
        collection_name="knowledge_chunks_test",
    )

    upsert_kwargs = qdrant.upsert.call_args.kwargs
    assert upsert_kwargs["collection_name"] == "knowledge_chunks_test"
    payload = upsert_kwargs["points"][0].payload
    assert payload["source_updated_at"] == int(updated.timestamp())
    assert payload["tenant_id"] == "1"
    assert payload["project_id"] == "1"


@patch("app.ingestion.common.upsert_chunks_legacy_delete_before")
@patch("app.ingestion.common.upsert_chunks_versioned")
def test_upsert_chunks_respects_legacy_flag(mock_versioned, mock_legacy, monkeypatch):
    from app.config import get_settings
    from app.ingestion.common import upsert_chunks

    monkeypatch.setenv("INDEXING_USE_LEGACY_DELETE_BEFORE", "true")
    get_settings.cache_clear()
    try:
        upsert_chunks(
            tenant_id=1,
            project_id=1,
            source_type="document",
            source_name="a.txt",
            source_url="u",
            chunks=[{"text": "x", "metadata": {}}],
        )
        mock_legacy.assert_called_once()
        mock_versioned.assert_not_called()
    finally:
        monkeypatch.delenv("INDEXING_USE_LEGACY_DELETE_BEFORE", raising=False)
        get_settings.cache_clear()
