from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from app.context_graph.models import ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.store import InMemoryContextGraphStore
from app.vectordb.delete import delete_chunks_by_source


def test_close_source_sets_valid_to_without_deleting_history():
    store = InMemoryContextGraphStore()
    project_source(
        store,
        ProjectSource(
            tenant_id=1,
            project_id=10,
            source_name="OPS/OPS-123",
            source_type="jira_issue",
            chunks=[
                {
                    "id": "c-jira",
                    "payload": {"tenant_id": "1", "project_id": "10", "metadata": {"issue_key": "OPS-123"}},
                }
            ],
            extra={"issue_key": "OPS-123", "status": "Open"},
        ),
    )
    closed_at = datetime(2026, 8, 16, tzinfo=UTC)
    closed = store.close_source_facts(
        tenant_id=1,
        project_id=10,
        source_name="OPS/OPS-123",
        source_type="jira_issue",
        closed_at=closed_at,
    )
    assert closed >= 1
    incident = store.get_node("incident:1:10:OPS-123")
    assert incident is not None
    assert incident.properties["valid_to"] is not None
    evidence = store.get_node("chunk:c-jira")
    assert evidence is not None
    assert evidence.properties["valid_to"] is not None
    later = store.traverse_evidence(
        tenant_id=1,
        project_id=10,
        seed_issue_keys=["OPS-123"],
        as_of=datetime(2026, 8, 17, tzinfo=UTC),
    )
    assert later == []


def test_delete_chunks_by_source_closes_graph_facts_fail_soft():
    with (
        patch("app.vectordb.delete.get_qdrant_client") as mock_qdrant,
        patch("app.vectordb.delete.get_settings") as mock_settings,
        patch("app.vectordb.delete.close_or_detach_context_graph_source") as mock_close,
    ):
        mock_settings.return_value = MagicMock(qdrant_collection="knowledge_chunks", rag_context_graph_enabled=True)
        mock_qdrant.return_value.delete = MagicMock()
        delete_chunks_by_source(
            tenant_id=1,
            project_id=10,
            source_name="OPS/OPS-123",
            source_type="jira_issue",
        )
        mock_close.assert_called_once()
        assert mock_close.call_args.kwargs["source_name"] == "OPS/OPS-123"
        assert mock_close.call_args.kwargs["source_type"] == "jira_issue"


def test_delete_still_succeeds_when_graph_close_raises():
    with (
        patch("app.vectordb.delete.get_qdrant_client") as mock_qdrant,
        patch("app.vectordb.delete.get_settings") as mock_settings,
        patch("app.vectordb.delete.close_or_detach_context_graph_source", side_effect=RuntimeError("bolt down")),
    ):
        mock_settings.return_value = MagicMock(qdrant_collection="knowledge_chunks", rag_context_graph_enabled=True)
        mock_qdrant.return_value.delete = MagicMock()
        deleted = delete_chunks_by_source(
            tenant_id=1,
            project_id=10,
            source_name="OPS/OPS-123",
            source_type="jira_issue",
        )
        assert deleted == 0
        mock_qdrant.return_value.delete.assert_called_once()
