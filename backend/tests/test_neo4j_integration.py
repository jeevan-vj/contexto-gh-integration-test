"""Live Neo4j Community integration. Skipped when Bolt is unreachable."""

from datetime import UTC, datetime, timedelta

import pytest

from app.context_graph.models import ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.store import Neo4jContextGraphStore

pytestmark = [pytest.mark.neo4j, pytest.mark.integration]


def _neo4j_available() -> bool:
    try:
        from neo4j import GraphDatabase

        from app.config import get_settings

        settings = get_settings()
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )
        driver.verify_connectivity()
        driver.close()
        return True
    except Exception:
        return False


@pytest.fixture
def neo4j_store():
    if not _neo4j_available():
        pytest.skip("Neo4j Bolt is not reachable")
    store = Neo4jContextGraphStore()
    store.initialize_schema()
    store.clear_contexto_nodes(tenant_id=91001)
    store.clear_contexto_nodes(tenant_id=91002)
    yield store
    store.clear_contexto_nodes(tenant_id=91001)
    store.clear_contexto_nodes(tenant_id=91002)


def test_neo4j_merge_traversal_and_isolation(neo4j_store):
    source = ProjectSource(
        tenant_id=91001,
        project_id=1,
        source_name="OPS/OPS-777",
        source_type="jira_issue",
        observed_at=datetime.now(UTC) - timedelta(days=1),
        chunks=[
            {
                "id": "neo-jira",
                "payload": {"tenant_id": "91001", "project_id": "1", "metadata": {"issue_key": "OPS-777", "status": "Open"}},
            }
        ],
        extra={"issue_key": "OPS-777", "status": "Open"},
    )
    project_source(neo4j_store, source)
    project_source(neo4j_store, source)
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="resolved_incident_777",
            source_type="resolved_incident",
            chunks=[{"id": "neo-res", "payload": {"tenant_id": "91001", "project_id": "1"}}],
            extra={
                "incident_resolution_id": 777,
                "issue_key": "OPS-777",
                "mode_summary": {"root_causes": [{"title": "lock wait"}]},
                "verification": {"passed": True},
            },
        ),
    )
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91002,
            project_id=1,
            source_name="OPS/OPS-777",
            source_type="jira_issue",
            chunks=[{"id": "neo-foreign", "payload": {"tenant_id": "91002", "metadata": {"issue_key": "OPS-777"}}}],
            extra={"issue_key": "OPS-777", "status": "Open"},
        ),
    )

    assert neo4j_store.count_nodes(label="Incident", tenant_id=91001) == 1
    hits = neo4j_store.traverse_evidence(tenant_id=91001, project_id=1, seed_issue_keys=["OPS-777"])
    assert "neo-res" in {hit.chunk_id for hit in hits}
    assert "neo-foreign" not in {hit.chunk_id for hit in hits}
