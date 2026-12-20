"""Recall gaps: approved-path ranking, temporal edges, body links, text seeds."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from app.agents.synthesis import (
    _build_citations_from_ids,
    _build_evidence_with_ids,
    _build_synthesis_system_prompt,
)
from app.context_graph.models import ProjectSource, query_match_tokens, should_project_source
from app.context_graph.projection import project_source
from app.context_graph.schema import traverse_evidence_cypher
from app.context_graph.search import search_incident_context
from app.context_graph.store import InMemoryContextGraphStore


def _jira(*, chunk_id="c-jira", text="OPS-123 checkout outage", observed_at=None):
    source = ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="OPS/OPS-123",
        source_type="jira_issue",
        chunks=[
            {
                "id": chunk_id,
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "chunk_text": text,
                    "metadata": {"issue_key": "OPS-123", "status": "Open"},
                },
            }
        ],
        extra={"issue_key": "OPS-123", "status": "Open", "provider": "jira"},
        observed_at=observed_at,
    )
    return source


def _resolution(*, chunk_id="c-res"):
    return ProjectSource(
        tenant_id=1,
        project_id=10,
        source_name="resolved_incident_7",
        source_type="resolved_incident",
        chunks=[
            {
                "id": chunk_id,
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "chunk_text": "Approved fix: raise MAX_CHANNELS to 80",
                },
            }
        ],
        extra={
            "incident_resolution_id": 7,
            "issue_key": "OPS-123",
            "mode_summary": {"root_causes": [{"title": "channel cap"}]},
            "verification": {"passed": True},
        },
    )


class TestTraversalContract:
    def test_cypher_uses_directed_incident_patterns(self):
        full = traverse_evidence_cypher(3)
        one_hop = traverse_evidence_cypher(1)
        assert "*1.." not in full
        assert "BELONGS_TO" not in full
        assert "HAS_FACT" not in full
        assert "RESOLVED_BY" in full
        assert "SUPPORTED_BY" in full
        assert "2 AS hops" in full
        assert "valid_to IS NULL OR" in full
        assert "2 AS hops" not in one_hop
        assert "SUPPORTED_BY" in one_hop

    def test_project_hub_does_not_return_another_incident(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira())
        project_source(store, _resolution())
        other = _jira(chunk_id="c-other", text="PAY-2 unrelated billing export")
        other.extra["issue_key"] = "PAY-2"
        other.source_name = "OPS/PAY-2"
        other.chunks[0]["payload"]["metadata"]["issue_key"] = "PAY-2"
        project_source(store, other)
        hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=["OPS-123"])
        found = {hit.chunk_id for hit in hits}
        assert "c-jira" in found
        assert "c-res" in found
        assert "c-other" not in found

    def test_chunk_seed_expands_within_the_incident(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira())
        project_source(store, _resolution())
        other = _jira(chunk_id="c-other", text="PAY-2 unrelated billing export")
        other.extra["issue_key"] = "PAY-2"
        other.source_name = "OPS/PAY-2"
        other.chunks[0]["payload"]["metadata"]["issue_key"] = "PAY-2"
        project_source(store, other)
        hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_chunk_ids=["c-jira"])
        found = {hit.chunk_id for hit in hits}
        assert "c-res" in found
        assert "c-other" not in found

    def test_resolution_path_returns_stored_facts(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira())
        resolution = _resolution()
        resolution.extra["mode_summary"] = {
            "root_causes": [{"title": "channel cap"}],
            "fix_steps": [{"title": "raise MAX_CHANNELS to 80"}],
        }
        resolution.extra["verification"] = {"passed": True, "summary": "window held at 80"}
        project_source(store, resolution)
        hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=["OPS-123"])
        approved = next(hit for hit in hits if hit.chunk_id == "c-res")
        direct = next(hit for hit in hits if hit.chunk_id == "c-jira")
        assert approved.root_causes == ("channel cap",)
        assert approved.actions == ("raise MAX_CHANNELS to 80",)
        assert approved.verification == "window held at 80"
        assert direct.root_causes == ()
        assert direct.actions == ()
        assert direct.verification is None

    def test_closed_edge_is_not_walked(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira())
        project_source(store, _resolution())
        for edge in store.edges:
            if edge.target_id == "chunk:c-res" or edge.source_id == "chunk:c-res":
                edge.properties["valid_to"] = "2026-04-01T00:00:00+00:00"
        hits = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["OPS-123"],
            as_of=datetime(2026, 5, 1, tzinfo=UTC),
        )
        assert "c-res" not in {hit.chunk_id for hit in hits}

    def test_approved_resolution_ranks_ahead_of_shorter_connector_chunk(self):
        store = InMemoryContextGraphStore()
        project_source(store, _jira())
        project_source(store, _resolution())
        hits = store.traverse_evidence(
            tenant_id=1,
            project_id=10,
            seed_issue_keys=["OPS-123"],
        )
        assert hits[0].chunk_id == "c-res"
        assert "RESOLVED_BY" in hits[0].path_rel_types

    def test_reprojection_keeps_original_edge_valid_from(self):
        store = InMemoryContextGraphStore()
        first = _jira(observed_at=datetime(2026, 1, 1, tzinfo=UTC))
        project_source(store, first)
        again = _jira(observed_at=datetime(2026, 6, 1, tzinfo=UTC))
        project_source(store, again)
        edge = next(item for item in store.edges if item.rel_type == "BELONGS_TO")
        assert str(edge.properties["valid_from"]).startswith("2026-01-01")


class TestBodyLinkedProjection:
    def test_slack_body_issue_key_projects_without_key_in_filename(self):
        chunks = [
            {
                "text": "War room: HB-9104 is the same MAX_CHANNELS failure as HB-4412.",
            }
        ]
        assert should_project_source("slack_message", "slack/incidents/2026-08-31", chunks) is True
        assert should_project_source("source_code", "alliance_bridge.py", chunks) is False

    def test_slack_message_links_every_mentioned_incident(self):
        store = InMemoryContextGraphStore()
        result = project_source(
            store,
            ProjectSource(
                tenant_id=1,
                project_id=10,
                source_name="slack/incidents/2026-08-31",
                source_type="slack_message",
                chunks=[
                    {
                        "id": "c-slack",
                        "payload": {
                            "tenant_id": "1",
                            "project_id": "10",
                            "chunk_text": "HB-9104 matches the HB-4412 channel cap.",
                            "source_type": "slack_message",
                        },
                    }
                ],
            ),
        )
        assert result["status"] == "completed"
        assert store.get_node("incident:1:10:HB-9104") is not None
        assert store.get_node("incident:1:10:HB-4412") is not None
        hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=["HB-4412"])
        assert "c-slack" in {hit.chunk_id for hit in hits}

    def test_body_link_does_not_replace_ticket_identity(self):
        store = InMemoryContextGraphStore()
        ticket = _jira(text="Alliance Access MAX_CHANNELS month-end settlement PEND_ACK")
        ticket.extra["issue_key"] = "HB-9104"
        ticket.source_name = "HB-9104-eom-pend-ack.md"
        ticket.chunks[0]["payload"]["metadata"]["issue_key"] = "HB-9104"
        project_source(store, ticket)
        project_source(
            store,
            ProjectSource(
                tenant_id=1,
                project_id=10,
                source_name="slack/incidents/2026-08-31",
                source_type="slack_message",
                chunks=[
                    {
                        "id": "c-slack",
                        "payload": {
                            "tenant_id": "1",
                            "project_id": "10",
                            "chunk_text": "War room: HB-9104 is the channel cap again.",
                            "source_type": "slack_message",
                        },
                    }
                ],
            ),
        )
        incident = store.get_node("incident:1:10:HB-9104")
        assert incident is not None
        assert incident.properties["source_type"] == "jira_issue"
        assert incident.properties["source_name"] == "HB-9104-eom-pend-ack.md"
        assert incident.properties["status"] == "Open"
        search_text = str(incident.properties["search_text"])
        assert "pend_ack" in search_text
        assert "war room" in search_text
        hits = store.traverse_evidence(tenant_id=1, project_id=10, seed_issue_keys=["HB-9104"])
        assert "c-slack" in {hit.chunk_id for hit in hits}


class TestTextSeed:
    def test_query_tokens_skip_stopwords(self):
        tokens = query_match_tokens("What fixed the alliance access max channels last time?")
        assert "alliance" in tokens
        assert "channels" in tokens
        assert "what" not in tokens
        assert "fixed" not in tokens

    def test_question_without_issue_key_reaches_prior_resolution(self):
        store = InMemoryContextGraphStore()
        source = _jira(text="Alliance Access MAX_CHANNELS month-end settlement PEND_ACK")
        source.extra["issue_key"] = "HB-4412"
        source.source_name = "HB-4412-resolved-mq-channels.md"
        source.chunks[0]["payload"]["metadata"]["issue_key"] = "HB-4412"
        project_source(store, source)
        resolution = _resolution()
        resolution.extra["issue_key"] = "HB-4412"
        project_source(store, resolution)

        class _Record:
            def __init__(self, point_id, payload):
                self.id = point_id
                self.payload = payload

        client = MagicMock()
        client.retrieve.return_value = [
            _Record(
                "c-res",
                {"tenant_id": "1", "project_id": "10", "chunk_text": "raise MAX_CHANNELS to 80"},
            )
        ]

        with (
            patch("app.context_graph.search.get_context_graph_store", return_value=store),
            patch("app.context_graph.search.get_qdrant_client", return_value=client),
        ):
            from app.config import Settings

            chunks, metrics = search_incident_context(
                query="Alliance Access month-end settlement stuck PEND_ACK. What fixed it last time?",
                tenant_id=1,
                project_id=10,
                settings=Settings(rag_context_graph_enabled=True),
            )
        assert metrics["used"] is True
        assert [chunk["id"] for chunk in chunks][0] == "c-res"
        assert chunks[0]["context_graph"]["authority"] == "human_approved"

    def test_explicit_issue_key_does_not_fuzzy_match_another_incident(self):
        store = InMemoryContextGraphStore()
        other = _jira(text="Alliance Access MAX_CHANNELS month-end settlement")
        other.extra["issue_key"] = "HB-4412"
        other.source_name = "HB-4412.md"
        other.chunks[0]["id"] = "c-4412"
        other.chunks[0]["payload"]["metadata"]["issue_key"] = "HB-4412"
        project_source(store, other)

        class _Record:
            def __init__(self, point_id, payload):
                self.id = point_id
                self.payload = payload

        client = MagicMock()
        client.retrieve.return_value = []
        with (
            patch("app.context_graph.search.get_context_graph_store", return_value=store),
            patch("app.context_graph.search.get_qdrant_client", return_value=client),
        ):
            from app.config import Settings

            search_incident_context(
                query="What is wrong with OPS-999 checkout?",
                tenant_id=1,
                project_id=10,
                settings=Settings(rag_context_graph_enabled=True),
            )
        # No OPS-999 nodes exist, so retrieve is not asked for the other incident's chunks.
        retrieved_ids = list(client.retrieve.call_args.kwargs.get("ids") or []) if client.retrieve.called else []
        assert "c-4412" not in retrieved_ids


class TestSynthesisPath:
    def test_evidence_carries_prior_resolution_and_citations_do_not(self):
        chunks = [
            {
                "id": "c-res",
                "score": 0.9,
                "payload": {
                    "chunk_text": "Approved fix",
                    "source_name": "resolved_incident_7",
                    "source_type": "resolved_incident",
                },
                "context_graph": {
                    "hops": 2,
                    "current": True,
                    "authority": "human_approved",
                    "path_rel_types": ["RESOLVED_BY", "SUPPORTED_BY"],
                    "root_causes": ["channel cap"],
                    "actions": ["raise MAX_CHANNELS to 80"],
                    "verification": "window held at 80",
                },
            }
        ]
        evidence, lookup = _build_evidence_with_ids(chunks)
        assert evidence[0]["prior_resolution"] is True
        assert evidence[0]["graph_path"] == ["RESOLVED_BY", "SUPPORTED_BY"]
        assert evidence[0]["root_causes"] == ["channel cap"]
        assert evidence[0]["actions"] == ["raise MAX_CHANNELS to 80"]
        assert evidence[0]["verification"] == "window held at 80"
        citations = _build_citations_from_ids(["c-res"], lookup, max_citations=4)
        assert "prior_resolution" not in citations[0]
        assert "graph_path" not in citations[0]
        assert "root_causes" not in citations[0]
        assert "actions" not in citations[0]
        assert "verification" not in citations[0]
        prompt = _build_synthesis_system_prompt(
            grounding_instruction="",
            attachment_instruction="",
            streaming=False,
        )
        assert "prior_resolution" in prompt
        assert "root_causes" in prompt
