"""Contracts for idempotent MERGE, temporal replacement, isolation, and fallback."""

from datetime import UTC, datetime, timedelta

from app.context_graph.models import GraphEdge, GraphNode, ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.search import search_incident_context
from app.context_graph.store import InMemoryContextGraphStore, NullContextGraphStore


def _jira_source(*, tenant_id=1, project_id=10, issue_key="OPS-123", status="Open", chunk_id="c-jira"):
    return ProjectSource(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=f"OPS/{issue_key}",
        source_type="jira_issue",
        chunks=[
            {
                "id": chunk_id,
                "payload": {
                    "tenant_id": str(tenant_id),
                    "project_id": str(project_id),
                    "metadata": {"issue_key": issue_key, "status": status, "provider": "jira"},
                },
            }
        ],
        extra={"issue_key": issue_key, "status": status, "provider": "jira"},
    )


def _resolution_source(*, tenant_id=1, project_id=10, issue_key="OPS-123", resolution_id=7, chunk_id="c-res"):
    return ProjectSource(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=f"resolved_incident_{resolution_id}",
        source_type="resolved_incident",
        chunks=[{"id": chunk_id, "payload": {"tenant_id": str(tenant_id), "project_id": str(project_id)}}],
        extra={
            "incident_resolution_id": resolution_id,
            "automation_run_id": 99,
            "issue_key": issue_key,
            "mode_summary": {"root_causes": [{"title": "DB pool saturation"}]},
            "verification": {"passed": True},
            "evidence_chunk_ids": ["c-jira"],
        },
    )


class TestContextGraphStore:
    def test_approved_resolution_lists_override_mode_summary_template(self):
        store = InMemoryContextGraphStore()
        source = _resolution_source()
        source.chunks[0]["payload"]["metadata"] = {
            "issue_key": "OPS-123",
            "incident_resolution_id": 7,
            "root_causes": [{"title": "DR restore left MAX_CHANNELS at 20"}],
            "fix_steps": [
                "Deploy 7.2.4 before raising channels",
                "Set MAX_CHANNELS=80",
            ],
        }
        source.extra["mode_summary"] = {
            "root_causes": [{"title": "raw heading dump"}],
            "fix_steps": ["Redeploy previous snapshot"],
        }
        project_source(store, source)
        cause = store.get_node("root_cause:1:7:0")
        first_action = store.get_node("action:1:7:0")
        second_action = store.get_node("action:1:7:1")
        assert cause is not None
        assert cause.properties["title"] == "DR restore left MAX_CHANNELS at 20"
        assert first_action is not None
        assert first_action.properties["title"] == "Deploy 7.2.4 before raising channels"
        assert second_action is not None
        assert second_action.properties["title"] == "Set MAX_CHANNELS=80"


    def test_repeated_projection_is_idempotent(self):
        store = InMemoryContextGraphStore()
        store.initialize_schema()
        source = _jira_source()
        project_source(store, source)
        project_source(store, source)
        assert store.count_nodes(label="Incident", tenant_id=1) == 1
        assert store.count_nodes(label="EvidenceChunk", tenant_id=1) == 1

    def test_status_change_closes_previous_fact(self):
        store = InMemoryContextGraphStore()
        first_at = datetime(2026, 1, 1, tzinfo=UTC)
        later = first_at + timedelta(days=3)
        source = _jira_source(status="Open")
        source.observed_at = first_at
        project_source(store, source)
        source.observed_at = later
        source.extra["status"] = "Resolved"
        source.chunks[0]["payload"]["metadata"]["status"] = "Resolved"
        project_source(store, source)

        open_fact = store.get_node("fact:1:10:OPS-123:status:Open")
        resolved_fact = store.get_node("fact:1:10:OPS-123:status:Resolved")
        assert open_fact is not None
        assert open_fact.properties["valid_to"] is not None
        assert resolved_fact is not None
        assert resolved_fact.properties["valid_to"] is None

    def test_bounded_typed_traversal_reaches_resolution_chunk(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira_source())
        project_source(store, _resolution_source())
        hits = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["OPS-123"],
            max_hops=3,
            limit=8,
        )
        chunk_ids = {hit.chunk_id for hit in hits}
        assert "c-res" in chunk_ids
        assert all(hit.hops <= 3 for hit in hits)

    def test_tenant_and_project_isolation(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira_source(tenant_id=1, project_id=10, chunk_id="c-home"))
        project_source(store, _resolution_source(tenant_id=1, project_id=10, chunk_id="c-home-res"))
        project_source(store, _jira_source(tenant_id=2, project_id=10, chunk_id="c-foreign"))
        project_source(store, _resolution_source(tenant_id=2, project_id=10, resolution_id=8, chunk_id="c-foreign-res"))
        project_source(store, _jira_source(tenant_id=1, project_id=99, issue_key="OPS-999", chunk_id="c-other-proj"))

        home = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=["OPS-123"])
        assert {hit.chunk_id for hit in home}.isdisjoint({"c-foreign", "c-foreign-res", "c-other-proj"})

        other_project = store.traverse_evidence(tenant_id=1, project_id=99, seed_issue_keys=["OPS-999"])
        assert all(hit.chunk_id == "c-other-proj" for hit in other_project)

    def test_as_of_excludes_later_resolution(self):
        store = InMemoryContextGraphStore()
        early = datetime(2026, 2, 1, tzinfo=UTC)
        later = datetime(2026, 3, 1, tzinfo=UTC)
        jira = _jira_source()
        jira.observed_at = early
        project_source(store, jira)
        resolution = _resolution_source()
        resolution.observed_at = later
        project_source(store, resolution)

        before = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["OPS-123"],
            as_of=datetime(2026, 2, 15, tzinfo=UTC),
        )
        after = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["OPS-123"],
            as_of=datetime(2026, 3, 15, tzinfo=UTC),
        )
        assert "c-res" not in {hit.chunk_id for hit in before}
        assert "c-res" in {hit.chunk_id for hit in after}

    def test_rejects_non_allowlisted_edge_type(self):
        store = InMemoryContextGraphStore()
        store.merge_node(GraphNode("a", ("Incident",), {"tenant_id": 1, "project_id": 10}))
        try:
            store.merge_edge(GraphEdge("a", "a", "HACKED_BY", {"tenant_id": 1}))
            raised = False
        except ValueError:
            raised = True
        assert raised is True

    def test_null_store_is_fail_soft(self):
        store = NullContextGraphStore()
        assert store.health()["enabled"] is False
        assert store.traverse_evidence(tenant_id=1, project_id=1) == []


class TestContextGraphSearchFallback:
    def test_disabled_graph_returns_empty_without_degrade(self, monkeypatch):
        from app.config import Settings

        chunks, metrics = search_incident_context(
            query="OPS-123 checkout outage",
            tenant_id=1,
            project_id=10,
            settings=Settings(rag_context_graph_enabled=False),
        )
        assert chunks == []
        assert metrics["used"] is False
        assert metrics["degraded"] is False

    def test_graph_exception_degrades(self, monkeypatch):
        from app.config import Settings

        class Boom:
            rag_context_graph_enabled = True
            context_graph_max_hops = 3
            qdrant_collection = "knowledge_chunks"

        def explode(**_kwargs):
            raise RuntimeError("bolt down")

        monkeypatch.setattr("app.context_graph.search.get_context_graph_store", explode)
        chunks, metrics = search_incident_context(
            query="OPS-123 checkout outage",
            tenant_id=1,
            project_id=10,
            settings=Boom(),
        )
        assert chunks == []
        assert metrics["degraded"] is True
