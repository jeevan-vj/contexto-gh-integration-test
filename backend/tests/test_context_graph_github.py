from app.context_graph.models import extract_github_refs, extract_issue_keys, seed_issue_keys_from_chunks
from app.context_graph.projection import project_source
from app.context_graph.store import InMemoryContextGraphStore
from app.context_graph.models import ProjectSource


def _github_issue_source():
    return ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="shopmax/checkout#912",
        source_type="github_issue",
        chunks=[
            {
                "id": "c-gh-issue",
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "source_type": "github_issue",
                    "metadata": {
                        "repo": "shopmax/checkout",
                        "issue_number": 912,
                        "provider": "github",
                    },
                },
            }
        ],
        extra={"repo": "shopmax/checkout", "issue_number": 912, "provider": "github"},
    )


def _github_pr_source():
    return ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="shopmax/checkout#905",
        source_type="github_pr",
        chunks=[
            {
                "id": "c-gh-pr",
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "source_type": "github_pr",
                    "metadata": {
                        "repo": "shopmax/checkout",
                        "pr_number": 905,
                        "issue_key": "shopmax/checkout#912",
                        "provider": "github",
                    },
                },
            }
        ],
        extra={
            "repo": "shopmax/checkout",
            "pr_number": 905,
            "issue_key": "shopmax/checkout#912",
            "provider": "github",
            "citations": [
                {
                    "id": "c-code",
                    "source_type": "source_code",
                    "source_name": "payment_gateway.py",
                    "file_path": "payment_gateway.py",
                }
            ],
            "evidence_chunk_ids": ["c-code"],
        },
    )


def _issue_keyed_document_source():
    return ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="SHOP-2201-checkout-timeout.md",
        source_type="document",
        chunks=[
            {
                "id": "c-doc",
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "source_type": "document",
                    "source_name": "SHOP-2201-checkout-timeout.md",
                    "metadata": {"issue_key": "SHOP-2201"},
                },
            }
        ],
        extra={"issue_key": "SHOP-2201"},
    )


def _resolution_with_code():
    return ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="resolved_incident_11",
        source_type="resolved_incident",
        chunks=[{"id": "c-res", "payload": {"tenant_id": "1", "project_id": "10"}}],
        extra={
            "incident_resolution_id": 11,
            "issue_key": "SHOP-2201",
            "mode_summary": {"root_causes": [{"title": "pool exhaustion"}]},
            "evidence_chunk_ids": ["c-code"],
            "citations": [
                {
                    "id": "c-code",
                    "source_type": "source_code",
                    "source_name": "payment_gateway.py",
                    "file_path": "src/payment_gateway.py",
                }
            ],
        },
    )


class TestGithubAndDocumentProjection:
    def test_extracts_github_and_jira_keys(self):
        assert extract_issue_keys("See SHOP-2201 and shopmax/checkout#912") == ["SHOP-2201"]
        assert extract_github_refs("shopmax/checkout#912 and #905", repo="shopmax/checkout") == [
            "shopmax/checkout#912",
            "shopmax/checkout#905",
        ]

    def test_seed_keys_from_chunk_metadata(self):
        keys = seed_issue_keys_from_chunks(
            [
                {
                    "payload": {
                        "source_name": "SHOP-2201-checkout-timeout.md",
                        "metadata": {"repo": "shopmax/checkout", "issue_number": 912},
                    }
                }
            ]
        )
        assert "SHOP-2201" in keys
        assert "shopmax/checkout#912" in keys

    def test_projects_github_issue_as_incident(self):
        store = InMemoryContextGraphStore()
        result = project_source(store, _github_issue_source())
        assert result["status"] == "completed"
        node = store.get_node("incident:1:10:shopmax/checkout#912")
        assert node is not None
        assert "Incident" in node.labels
        assert store.count_nodes(label="EvidenceChunk", tenant_id=1) == 1

    def test_projects_issue_keyed_document(self):
        store = InMemoryContextGraphStore()
        result = project_source(store, _issue_keyed_document_source())
        assert result["status"] == "completed"
        node = store.get_node("incident:1:10:SHOP-2201")
        assert node is not None
        assert node.properties["source_type"] == "document"

    def test_projects_pr_and_code_evidence(self):
        store = InMemoryContextGraphStore()
        project_source(store, _github_issue_source())
        result = project_source(store, _github_pr_source())
        assert result["status"] == "completed"
        pr = store.get_node("pr:1:10:shopmax/checkout#905")
        assert pr is not None
        assert "PullRequest" in pr.labels
        code = store.get_node("chunk:c-code")
        assert code is not None
        assert code.properties.get("file_path") == "payment_gateway.py"
        hits = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["shopmax/checkout#912"],
        )
        assert {hit.chunk_id for hit in hits} >= {"c-gh-issue", "c-gh-pr", "c-code"}

    def test_resolution_attaches_source_code_path(self):
        store = InMemoryContextGraphStore()
        project_source(store, _issue_keyed_document_source())
        project_source(store, _resolution_with_code())
        code = store.get_node("chunk:c-code")
        assert code is not None
        assert code.properties.get("file_path") == "src/payment_gateway.py"
        assert "EvidenceChunk" in code.labels
