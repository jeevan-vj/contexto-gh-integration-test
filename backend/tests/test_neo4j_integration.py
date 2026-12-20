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


def test_neo4j_status_change_closes_previous_fact(neo4j_store):
    opened = datetime.now(UTC) - timedelta(hours=2)
    closed = datetime.now(UTC) - timedelta(hours=1)
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="OPS/OPS-888",
            source_type="jira_issue",
            observed_at=opened,
            chunks=[
                {
                    "id": "neo-status-open",
                    "payload": {
                        "tenant_id": "91001",
                        "project_id": "1",
                        "metadata": {"issue_key": "OPS-888", "status": "Open"},
                    },
                }
            ],
            extra={"issue_key": "OPS-888", "status": "Open"},
        ),
    )
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="OPS/OPS-888",
            source_type="jira_issue",
            observed_at=closed,
            chunks=[
                {
                    "id": "neo-status-resolved",
                    "payload": {
                        "tenant_id": "91001",
                        "project_id": "1",
                        "metadata": {"issue_key": "OPS-888", "status": "Resolved"},
                    },
                }
            ],
            extra={"issue_key": "OPS-888", "status": "Resolved"},
        ),
    )
    assert neo4j_store.count_nodes(label="Incident", tenant_id=91001) == 1
    open_fact = neo4j_store.get_node("fact:91001:1:OPS-888:status:Open")
    resolved_fact = neo4j_store.get_node("fact:91001:1:OPS-888:status:Resolved")
    assert open_fact is not None
    assert resolved_fact is not None
    assert open_fact.properties.get("valid_to") is not None
    assert resolved_fact.properties.get("valid_to") in (None, "")


def test_neo4j_close_on_delete_hides_current_evidence(neo4j_store):
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="OPS/OPS-999",
            source_type="jira_issue",
            chunks=[
                {
                    "id": "neo-close",
                    "payload": {"tenant_id": "91001", "project_id": "1", "metadata": {"issue_key": "OPS-999"}},
                }
            ],
            extra={"issue_key": "OPS-999", "status": "Open"},
        ),
    )
    closed = neo4j_store.close_source_facts(
        tenant_id=91001,
        project_id=1,
        source_name="OPS/OPS-999",
        source_type="jira_issue",
        closed_at=datetime.now(UTC),
    )
    assert closed >= 1
    later = neo4j_store.traverse_evidence(
        tenant_id=91001,
        project_id=1,
        seed_issue_keys=["OPS-999"],
        as_of=datetime.now(UTC) + timedelta(seconds=1),
    )
    assert "neo-close" not in {hit.chunk_id for hit in later}
    incident = neo4j_store.get_node("incident:91001:1:OPS-999")
    assert incident is not None


def test_neo4j_projects_github_pr_and_source_code(neo4j_store):
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="ops/checkout#12",
            source_type="github_issue",
            chunks=[
                {
                    "id": "neo-gh-issue",
                    "payload": {
                        "tenant_id": "91001",
                        "project_id": "1",
                        "metadata": {"repo": "ops/checkout", "issue_number": 12},
                    },
                }
            ],
            extra={"repo": "ops/checkout", "issue_number": 12},
        ),
    )
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="ops/checkout#9",
            source_type="github_pr",
            chunks=[
                {
                    "id": "neo-gh-pr",
                    "payload": {
                        "tenant_id": "91001",
                        "project_id": "1",
                        "metadata": {"repo": "ops/checkout", "pr_number": 9, "issue_key": "ops/checkout#12"},
                    },
                }
            ],
            extra={
                "repo": "ops/checkout",
                "pr_number": 9,
                "issue_key": "ops/checkout#12",
                "evidence_chunk_ids": ["neo-code"],
                "citations": [
                    {
                        "id": "neo-code",
                        "source_type": "source_code",
                        "source_name": "gateway.py",
                        "file_path": "src/gateway.py",
                    }
                ],
            },
        ),
    )
    code = neo4j_store.get_node("chunk:neo-code")
    assert code is not None
    assert code.properties.get("file_path") == "src/gateway.py"
    hits = neo4j_store.traverse_evidence(
        tenant_id=91001,
        project_id=1,
        seed_issue_keys=["ops/checkout#12"],
    )
    assert {hit.chunk_id for hit in hits} >= {"neo-gh-issue", "neo-gh-pr", "neo-code"}


def test_neo4j_project_hub_does_not_cross_incidents(neo4j_store):
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="OPS/PAY-1",
            source_type="jira_issue",
            chunks=[
                {
                    "id": "neo-pay-1",
                    "payload": {"tenant_id": "91001", "project_id": "1", "metadata": {"issue_key": "PAY-1"}},
                }
            ],
            extra={"issue_key": "PAY-1", "status": "Open"},
        ),
    )
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="resolved_incident_pay1",
            source_type="resolved_incident",
            chunks=[{"id": "neo-pay-1-res", "payload": {"tenant_id": "91001", "project_id": "1"}}],
            extra={
                "incident_resolution_id": 9101,
                "issue_key": "PAY-1",
                "mode_summary": {
                    "root_causes": [{"title": "replay window"}],
                    "fix_steps": [{"title": "set window to 420"}],
                },
                "verification": {"passed": True, "summary": "retry stayed inside the window"},
            },
        ),
    )
    project_source(
        neo4j_store,
        ProjectSource(
            tenant_id=91001,
            project_id=1,
            source_name="OPS/PAY-2",
            source_type="jira_issue",
            chunks=[
                {
                    "id": "neo-pay-2",
                    "payload": {"tenant_id": "91001", "project_id": "1", "metadata": {"issue_key": "PAY-2"}},
                }
            ],
            extra={"issue_key": "PAY-2", "status": "Open"},
        ),
    )
    hits = neo4j_store.traverse_evidence(tenant_id=91001, project_id=1, seed_issue_keys=["PAY-1"])
    found = {hit.chunk_id: hit for hit in hits}
    assert "neo-pay-2" not in found
    assert "neo-pay-1" in found
    approved = found["neo-pay-1-res"]
    assert "RESOLVED_BY" in approved.path_rel_types
    assert approved.root_causes == ("replay window",)
    assert approved.actions == ("set window to 420",)
    assert approved.verification == "retry stayed inside the window"
