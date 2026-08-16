"""In-process incident context-graph scenario (no live Neo4j required)."""

from datetime import UTC, datetime

from app.context_graph.models import ProjectSource, extract_issue_keys
from app.context_graph.projection import project_source
from app.context_graph.store import InMemoryContextGraphStore


def test_incident_path_reprojection_and_isolation_scenario():
    store = InMemoryContextGraphStore()
    store.initialize_schema()

    jira = ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="OPS/OPS-123",
        source_type="jira_issue",
        observed_at=datetime(2026, 4, 1, tzinfo=UTC),
        chunks=[
            {
                "id": "seed-jira",
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "metadata": {"issue_key": "OPS-123", "status": "Open"},
                },
            }
        ],
        extra={"issue_key": "OPS-123", "status": "Open", "provider": "jira", "connector_instance_id": 3},
    )
    project_source(store, jira)
    project_source(store, jira)

    resolution = ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="resolved_incident_11",
        source_type="resolved_incident",
        observed_at=datetime(2026, 4, 2, tzinfo=UTC),
        chunks=[{"id": "seed-res", "payload": {"tenant_id": "1", "project_id": "10"}}],
        extra={
            "incident_resolution_id": 11,
            "automation_run_id": 44,
            "issue_key": "OPS-123",
            "mode_summary": {"root_causes": [{"title": "pool saturation"}], "fix_steps": [{"title": "raise pool"}]},
            "verification": {"passed": True},
            "evidence_chunk_ids": ["seed-jira"],
            "citations": [{"id": "seed-jira"}],
        },
    )
    project_source(store, resolution)
    project_source(store, resolution)

    assert store.count_nodes(label="Incident", tenant_id=1) == 1
    assert store.count_nodes(label="IncidentResolution", tenant_id=1) == 1
    assert store.get_node("root_cause:1:11:0") is not None
    assert store.get_node("action:1:11:0") is not None
    assert store.get_node("verification:1:11") is not None

    foreign = ProjectSource(
        tenant_id=2,
        project_id=10,
        source_name="OPS/OPS-123",
        source_type="jira_issue",
        chunks=[{"id": "foreign-jira", "payload": {"tenant_id": "2", "metadata": {"issue_key": "OPS-123"}}}],
        extra={"issue_key": "OPS-123", "status": "Open"},
    )
    project_source(store, foreign)

    hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=extract_issue_keys("similar to OPS-123"))
    ids = {hit.chunk_id for hit in hits}
    assert "seed-res" in ids
    assert "foreign-jira" not in ids

    before = store.traverse_evidence(
        tenant_id=1,
        project_id=10,
        seed_issue_keys=["OPS-123"],
        as_of=datetime(2026, 4, 1, 12, tzinfo=UTC),
    )
    assert "seed-res" not in {hit.chunk_id for hit in before}
