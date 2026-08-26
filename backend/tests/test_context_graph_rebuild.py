"""Rebuild must rehydrate source_code evidence from Qdrant point IDs."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.context_graph.models import SUPPORTED_SOURCE_TYPES
from app.context_graph.rebuild import rebuild_context_graph
from app.context_graph.store import InMemoryContextGraphStore


def test_source_code_is_not_a_first_class_incident_source():
    assert "source_code" not in SUPPORTED_SOURCE_TYPES


class _Point:
    def __init__(self, point_id: str, payload: dict):
        self.id = point_id
        self.payload = payload


def _pr_point() -> _Point:
    return _Point(
        "c-pr-905",
        {
            "tenant_id": "1",
            "project_id": "10",
            "source_name": "shopmax/checkout#905",
            "source_type": "github_pr",
            "metadata": {
                "repo": "shopmax/checkout",
                "pr_number": 905,
                "issue_key": "SHOP-2201",
                "evidence_chunk_ids": ["c-code-pg"],
            },
        },
    )


def _code_point() -> _Point:
    return _Point(
        "c-code-pg",
        {
            "tenant_id": "1",
            "project_id": "10",
            "source_name": "payment_gateway.py",
            "source_type": "source_code",
            "file_path": "src/payment_gateway.py",
            "metadata": {"file_path": "src/payment_gateway.py", "issue_key": "SHOP-2201"},
        },
    )


def _scroll_side_effect(*_args, scroll_filter=None, **_kwargs):
    conditions = getattr(scroll_filter, "must", None) or []
    source_type = None
    for condition in conditions:
        key = getattr(condition, "key", None)
        match = getattr(condition, "match", None)
        value = getattr(match, "value", None) if match is not None else None
        if key == "source_type":
            source_type = value
    if source_type == "github_pr":
        return ([_pr_point()], None)
    return ([], None)


def _resolution_row() -> MagicMock:
    row = MagicMock()
    row.id = 2201
    row.tenant_id = 1
    row.project_id = 10
    row.automation_run_id = None
    row.external_issue_key = "SHOP-2201"
    row.summary = {
        "issue_key": "SHOP-2201",
        "mode_summary": {"root_causes": [{"title": "pool exhaustion"}]},
        "verification": {"passed": True},
        "evidence_chunk_ids": ["c-code-pg"],
        "citations": [{"id": "c-code-pg", "source_type": "source_code"}],
    }
    return row


def test_rebuild_reattaches_source_code_file_path_from_qdrant_ids():
    store = InMemoryContextGraphStore()
    store.initialize_schema()
    qdrant = MagicMock()
    qdrant.scroll.side_effect = _scroll_side_effect
    qdrant.retrieve.return_value = [_code_point()]
    db = MagicMock()
    db.scalars.return_value.all.return_value = [_resolution_row()]
    settings = SimpleNamespace(qdrant_collection="knowledge_chunks")

    with (
        patch("app.context_graph.rebuild.get_context_graph_store", return_value=store),
        patch("app.context_graph.rebuild.get_qdrant_client", return_value=qdrant),
        patch("app.context_graph.rebuild.get_settings", return_value=settings),
        patch("app.context_graph.rebuild.SessionLocal", return_value=db),
        patch(
            "app.context_graph.rebuild.search_chunks_by_source",
            return_value=[{"id": "c-res-2201", "payload": {"tenant_id": "1", "project_id": "10"}}],
        ),
    ):
        first = rebuild_context_graph(tenant_id=1)
        second = rebuild_context_graph(tenant_id=1)

    assert first["qdrant_sources"] == 1
    assert first["resolutions"] == 1
    code = store.get_node("chunk:c-code-pg")
    assert code is not None
    assert code.properties.get("file_path") == "src/payment_gateway.py"
    assert "EvidenceChunk" in code.labels
    assert store.count_nodes(label="Incident", tenant_id=1) == 1
    assert store.count_nodes(label="PullRequest", tenant_id=1) == 1
    assert store.count_nodes(label="IncidentResolution", tenant_id=1) == 1
    assert second["qdrant_sources"] == 1
    qdrant.retrieve.assert_called()
    retrieve_ids = qdrant.retrieve.call_args.kwargs.get("ids") or qdrant.retrieve.call_args[1].get("ids")
    assert "c-code-pg" in retrieve_ids
