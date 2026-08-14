"""Tests for time-window + actor filtered retrieval used by briefings."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from qdrant_client.http import models as qm

from app.vectordb.search import _build_tenant_filter, scroll_activity_chunks, search_chunks


def test_build_tenant_filter_includes_time_and_actor_conditions():
    after = datetime(2026, 8, 13, 0, 0, tzinfo=UTC)
    before = datetime(2026, 8, 14, 0, 0, tzinfo=UTC)
    flt = _build_tenant_filter(
        tenant_id=1,
        project_id=2,
        updated_after=after,
        updated_before=before,
        actor_ids=["UADA"],
        actor_logins=["ada"],
        assignee_ids=["jira-ada"],
    )
    assert isinstance(flt, qm.Filter)
    assert flt.must is not None
    # tenant + project + range + actor OR-group
    assert len(flt.must) == 4


def test_search_chunks_passes_activity_filters_to_qdrant():
    mock_client = MagicMock()
    mock_client.query_points.return_value = MagicMock(points=[])

    with patch("app.vectordb.search.get_qdrant_client", return_value=mock_client):
        with patch("app.vectordb.search.get_settings") as mock_settings:
            settings = MagicMock()
            settings.qdrant_collection = "knowledge_chunks"
            settings.rag_top_k = 5
            settings.rag_score_threshold = 0.0
            settings.rag_hybrid_search_enabled = False
            mock_settings.return_value = settings
            search_chunks(
                query_vector=[0.1, 0.2],
                tenant_id=1,
                project_id=2,
                updated_after=datetime(2026, 8, 13, tzinfo=UTC),
                actor_logins=["ada"],
            )

    kwargs = mock_client.query_points.call_args.kwargs
    assert kwargs["query_filter"] is not None
    must = kwargs["query_filter"].must
    assert any(getattr(c, "key", None) == "source_updated_at" for c in must)


def test_scroll_activity_chunks_excludes_other_tenants():
    foreign = MagicMock()
    foreign.id = "1"
    foreign.payload = {"tenant_id": "99", "source_name": "x"}
    own = MagicMock()
    own.id = "2"
    own.payload = {"tenant_id": "1", "source_name": "y", "actor_login": "ada"}

    mock_client = MagicMock()
    mock_client.scroll.return_value = ([foreign, own], None)

    with patch("app.vectordb.search.get_qdrant_client", return_value=mock_client):
        with patch("app.vectordb.search.get_settings") as mock_settings:
            settings = MagicMock()
            settings.qdrant_collection = "knowledge_chunks"
            mock_settings.return_value = settings
            items = scroll_activity_chunks(
                tenant_id=1,
                project_id=2,
                actor_logins=["ada"],
                updated_after=datetime(2026, 8, 13, tzinfo=UTC),
            )

    assert len(items) == 1
    assert items[0]["payload"]["tenant_id"] == "1"
