"""EKR-006: citation chunk identity from synthesis through persistence, draft and approval."""

import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.synthesis import synthesis_node
from app.config import Settings
from app.models.db import (
    ChatMessageDB,
    ChatSession,
    IncidentResolution,
    Project,
    Tenant,
    User,
)

CHUNK_POOL = "11111111-1111-5111-8111-111111111111"
CHUNK_RUNBOOK = "22222222-2222-5222-8222-222222222222"
CHUNK_UNCITED = "33333333-3333-5333-8333-333333333333"
FORGED = "99999999-9999-5999-8999-999999999999"


def retrieved_chunks(tenant_id: int, project_id: int, tenant_name: str = "") -> list[dict]:
    def chunk(point_id: str, source_name: str, text: str, score: float) -> dict:
        return {
            "id": point_id,
            "score": score,
            "payload": {
                "chunk_text": text,
                "source_name": source_name,
                "source_type": "jira_issue",
                "tenant_id": str(tenant_id),
                "project_id": str(project_id),
                "tenant_name": tenant_name,
                "metadata": {},
            },
        }

    return [
        chunk(CHUNK_POOL, "jira/APX-101", "APX-101 MQ consumer lag fixed by raising consumer pool to 20.", 0.92),
        chunk(CHUNK_RUNBOOK, "runbooks/mq-lag.md", "Runbook: verify lag below 100 after pool change.", 0.88),
        chunk(CHUNK_UNCITED, "jira/APX-077", "APX-077 unrelated portal CSS defect.", 0.41),
    ]


def fake_llm(citation_ids: list[str]) -> MagicMock:
    response = MagicMock()
    response.content = json.dumps(
        {
            "answer": "APX-101: raise the MQ consumer pool to 20, then confirm lag stays below 100.",
            "confidence": 0.9,
            "citation_ids": citation_ids,
            "has_sufficient_evidence": True,
        }
    )
    llm = MagicMock()
    llm.invoke.return_value = response
    return llm


def synthesis_settings() -> Settings:
    return Settings(
        rag_allow_general_knowledge=False,
        rag_require_citation_for_claims=True,
        rag_max_citations=5,
        rag_synthesis_max_retries=0,
        llm_provider="openai",
    )


def graph_running_real_synthesis(chunks: list[dict], citation_ids: list[str]) -> MagicMock:
    """Mocked compiled graph whose invoke runs the production synthesis node on fixed retrieval."""

    def invoke(invoke_input: dict, _config: dict | None = None) -> dict:
        state = {**invoke_input, "retrieved_chunks": chunks, "insufficient_evidence": False, "needs_clarification": False}
        with (
            patch("app.agents.synthesis.get_settings", return_value=synthesis_settings()),
            patch("app.agents.synthesis.get_chat_llm_for_request", return_value=fake_llm(citation_ids)),
            patch("app.agents.synthesis.get_stream_queue", return_value=None),
        ):
            return synthesis_node(state)

    graph = MagicMock()
    graph.invoke.side_effect = invoke
    return graph


def sse_events(response, event_type: str) -> list[dict]:
    events = []
    for line in response.content.decode("utf-8").split("\n"):
        if line.startswith("data:"):
            event = json.loads(line.removeprefix("data: "))
            if event["type"] == event_type:
                events.append(event["payload"])
    return events


def create_session(client: TestClient, headers: dict, body: dict) -> int:
    response = client.post("/api/sessions", json={"title": "New Chat", **body}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def chat_into_session(client, headers, tenant: Tenant, project: Project, citation_ids: list[str]):
    session_id = create_session(client, headers, {"tenant_id": tenant.id, "project_id": project.id})
    graph = graph_running_real_synthesis(retrieved_chunks(tenant.id, project.id, tenant.name), citation_ids)
    with patch("app.api.chat.get_graph", return_value=graph):
        response = client.post(
            "/api/chat",
            json={
                "message": "APX-101 MQ consumer lag is back, what fixed it last time?",
                "tenant_id": tenant.id,
                "project_id": project.id,
                "session_id": session_id,
            },
            headers=headers,
        )
    assert response.status_code == 200, response.text
    assert not sse_events(response, "error"), sse_events(response, "error")
    return session_id, response


def assistant_message(db: Session, session_id: int) -> ChatMessageDB:
    message = db.scalar(
        select(ChatMessageDB).where(ChatMessageDB.session_id == session_id, ChatMessageDB.role == "assistant")
    )
    assert message is not None
    return message


class TestPersistedIdentity:
    def test_persisted_message_keeps_cited_and_retrieved_ids(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, response = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL, CHUNK_RUNBOOK])

        assert [c["id"] for c in sse_events(response, "citation")] == [CHUNK_POOL, CHUNK_RUNBOOK]
        message = assistant_message(db_session, session_id)
        citations = json.loads(message.citations_json)
        assert [c["id"] for c in citations] == [CHUNK_POOL, CHUNK_RUNBOOK]
        trace = json.loads(message.agent_trace_json)
        assert trace["cited_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK]
        assert trace["retrieved_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK, CHUNK_UNCITED]

    def test_session_history_exposes_citation_ids(self, client, auth_headers, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])

        history = client.get(f"/api/sessions/{session_id}/messages", headers=auth_headers)
        assert history.status_code == 200
        body = history.json()
        messages = body["messages"] if isinstance(body, dict) else body
        assistant = next(m for m in messages if m["role"] == "assistant")
        assert [c["id"] for c in assistant["citations"]] == [CHUNK_POOL]


class TestDraftFromRealChat:
    def test_draft_and_approval_carry_the_cited_ids(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL, CHUNK_RUNBOOK])

        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers)
        assert draft.status_code == 200, draft.text
        draft_body = draft.json()
        assert draft_body["evidence_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK]
        assert [c["id"] for c in draft_body["citations"]] == [CHUNK_POOL, CHUNK_RUNBOOK]

        with (
            patch("app.api.incident_memory.upsert_chunks", return_value=1) as mock_upsert,
            patch("app.api.incident_memory.enqueue_context_graph_projection"),
        ):
            approved = client.post(
                f"/api/incident-memory/sessions/{session_id}/approve", headers=auth_headers, json=draft_body
            )

        assert approved.status_code == 200, approved.text
        incident = db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session_id))
        assert incident.summary["evidence_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK]
        metadata = mock_upsert.call_args.kwargs["chunks"][0]["metadata"]
        assert metadata["evidence_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK]
        assert [c["id"] for c in metadata["citations"]] == [CHUNK_POOL, CHUNK_RUNBOOK]

    def test_uncited_retrieval_is_not_presented_as_evidence(self, client, auth_headers, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])

        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        assert draft["evidence_chunk_ids"] == [CHUNK_POOL]

    def test_legacy_message_without_ids_still_approves(self, client, auth_headers, db_session, test_tenant, test_project, test_user):
        session_id = create_session(client, auth_headers, {"tenant_id": test_tenant.id, "project_id": test_project.id})
        db_session.add_all(
            [
                ChatMessageDB(session_id=session_id, role="user", content="APX-101 lag again"),
                ChatMessageDB(
                    session_id=session_id,
                    role="assistant",
                    content="Raise the pool.",
                    citations_json=json.dumps([{"source_name": "jira/APX-101", "source_type": "jira_issue", "snippet": "pool"}]),
                ),
            ]
        )
        db_session.commit()

        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        assert draft["evidence_chunk_ids"] == []
        with (
            patch("app.api.incident_memory.upsert_chunks", return_value=1),
            patch("app.api.incident_memory.enqueue_context_graph_projection"),
        ):
            approved = client.post(f"/api/incident-memory/sessions/{session_id}/approve", headers=auth_headers, json=draft)
        assert approved.status_code == 200, approved.text


class TestUnknownIdsRejected:
    def test_forged_model_id_is_dropped_everywhere(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, response = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL, FORGED])

        assert FORGED not in [c.get("id") for c in sse_events(response, "citation")]
        message = assistant_message(db_session, session_id)
        assert FORGED not in message.citations_json
        assert FORGED not in message.agent_trace_json
        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        assert draft["evidence_chunk_ids"] == [CHUNK_POOL]

    def approve(self, client, headers, session_id: int, body: dict):
        with (
            patch("app.api.incident_memory.upsert_chunks", return_value=1) as mock_upsert,
            patch("app.api.incident_memory.enqueue_context_graph_projection") as mock_proj,
        ):
            response = client.post(f"/api/incident-memory/sessions/{session_id}/approve", headers=headers, json=body)
        return response, mock_upsert, mock_proj

    def test_approval_rejects_evidence_ids_the_session_never_retrieved(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])

        response, mock_upsert, mock_proj = self.approve(
            client, auth_headers, session_id, {"evidence_chunk_ids": [CHUNK_POOL, FORGED]}
        )

        assert response.status_code == 422
        mock_upsert.assert_not_called()
        mock_proj.assert_not_called()
        assert db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session_id)) is None

    def test_approval_rejects_citation_with_unknown_id(self, client, auth_headers, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])
        forged = {"id": FORGED, "source_name": "jira/OTHER-1", "source_type": "jira_issue", "snippet": "x"}

        response, mock_upsert, _ = self.approve(client, auth_headers, session_id, {"citations": [forged]})

        assert response.status_code == 422
        mock_upsert.assert_not_called()

    def test_approval_rejects_unpersisted_citation_without_id(self, client, auth_headers, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])
        invented = {"source_name": "jira/INVENTED-9", "source_type": "jira_issue", "snippet": "made up"}

        response, mock_upsert, _ = self.approve(client, auth_headers, session_id, {"citations": [invented]})

        assert response.status_code == 422
        mock_upsert.assert_not_called()

    def test_approval_allows_retrieved_but_uncited_evidence(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])

        response, _, _ = self.approve(
            client, auth_headers, session_id, {"evidence_chunk_ids": [CHUNK_POOL, CHUNK_UNCITED]}
        )

        assert response.status_code == 200, response.text
        incident = db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session_id))
        assert incident.summary["evidence_chunk_ids"] == [CHUNK_POOL, CHUNK_UNCITED]

    def test_duplicate_ids_are_stored_once(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])
        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        citation = draft["citations"][0]

        response, mock_upsert, _ = self.approve(
            client,
            auth_headers,
            session_id,
            {"evidence_chunk_ids": [CHUNK_POOL, CHUNK_POOL], "citations": [citation, citation]},
        )

        assert response.status_code == 200, response.text
        metadata = mock_upsert.call_args.kwargs["chunks"][0]["metadata"]
        assert metadata["evidence_chunk_ids"] == [CHUNK_POOL]
        assert metadata["citations"] == [citation]

    def test_edited_citation_is_replaced_by_the_persisted_one(self, client, auth_headers, db_session, test_tenant, test_project):
        session_id, _ = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])
        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        tampered = {**draft["citations"][0], "source_name": "jira/OTHER-TENANT-1", "file_path": "secrets.py"}

        response, mock_upsert, _ = self.approve(client, auth_headers, session_id, {"citations": [tampered]})

        assert response.status_code == 200, response.text
        stored = mock_upsert.call_args.kwargs["chunks"][0]["metadata"]["citations"]
        assert stored == draft["citations"]


@pytest.fixture
def second_tenant(db_session: Session, test_user: User) -> Tenant:
    tenant = Tenant(name="Globex Support")
    db_session.add(tenant)
    db_session.flush()
    test_user.tenants.append(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


class TestScopeModes:
    def test_chat_rejects_tenant_that_differs_from_the_session(
        self, client, auth_headers, db_session, test_tenant, test_project, second_tenant
    ):
        session_id = create_session(client, auth_headers, {"tenant_id": test_tenant.id, "project_id": test_project.id})
        graph = graph_running_real_synthesis(retrieved_chunks(second_tenant.id, 0, second_tenant.name), [CHUNK_POOL])
        with patch("app.api.chat.get_graph", return_value=graph):
            response = client.post(
                "/api/chat",
                json={"message": "MQ lag fix?", "tenant_id": second_tenant.id, "session_id": session_id},
                headers=auth_headers,
            )

        assert response.status_code == 422
        graph.invoke.assert_not_called()
        assert db_session.scalar(select(ChatMessageDB).where(ChatMessageDB.session_id == session_id)) is None

    def test_chat_rejects_project_that_differs_from_the_session(
        self, client, auth_headers, db_session, test_tenant, test_project
    ):
        other_project = Project(name="Other project", tenant_id=test_tenant.id)
        db_session.add(other_project)
        db_session.commit()
        session_id = create_session(client, auth_headers, {"tenant_id": test_tenant.id, "project_id": test_project.id})
        graph = graph_running_real_synthesis(retrieved_chunks(test_tenant.id, other_project.id), [CHUNK_POOL])
        with patch("app.api.chat.get_graph", return_value=graph):
            response = client.post(
                "/api/chat",
                json={
                    "message": "MQ lag fix?",
                    "tenant_id": test_tenant.id,
                    "project_id": other_project.id,
                    "session_id": session_id,
                },
                headers=auth_headers,
            )

        assert response.status_code == 422
        graph.invoke.assert_not_called()

    def test_session_rejects_project_from_another_tenant(self, client, auth_headers, db_session, second_tenant, test_project):
        response = client.post(
            "/api/sessions",
            json={"title": "New Chat", "tenant_id": second_tenant.id, "project_id": test_project.id},
            headers=auth_headers,
        )

        assert response.status_code == 422
        assert db_session.scalar(select(ChatSession).where(ChatSession.tenant_id == second_tenant.id)) is None

    def test_approval_ignores_persisted_citations_from_another_tenant(
        self, client, auth_headers, db_session, test_tenant, test_project, second_tenant
    ):
        session_id = create_session(client, auth_headers, {"tenant_id": test_tenant.id, "project_id": test_project.id})
        foreign = {"id": CHUNK_RUNBOOK, "source_name": "runbooks/globex.md", "source_type": "document",
                   "snippet": "globex", "tenant_id": second_tenant.id}
        db_session.add_all(
            [
                ChatMessageDB(session_id=session_id, role="user", content="lag"),
                ChatMessageDB(
                    session_id=session_id,
                    role="assistant",
                    content="answer",
                    citations_json=json.dumps([foreign]),
                    agent_trace_json=json.dumps({"cited_chunk_ids": [CHUNK_RUNBOOK]}),
                ),
            ]
        )
        db_session.commit()

        draft = client.post(f"/api/incident-memory/sessions/{session_id}/draft", headers=auth_headers).json()
        assert draft["citations"] == []
        assert draft["evidence_chunk_ids"] == []
        with (
            patch("app.api.incident_memory.upsert_chunks", return_value=1) as mock_upsert,
            patch("app.api.incident_memory.enqueue_context_graph_projection"),
        ):
            response = client.post(
                f"/api/incident-memory/sessions/{session_id}/approve",
                headers=auth_headers,
                json={"citations": [foreign], "evidence_chunk_ids": [CHUNK_RUNBOOK]},
            )
        assert response.status_code == 422
        mock_upsert.assert_not_called()

    def test_scoped_citations_keep_tenant_metadata_and_id(self, client, auth_headers, test_tenant, test_project):
        _session_id, response = chat_into_session(client, auth_headers, test_tenant, test_project, [CHUNK_POOL])

        citation = sse_events(response, "citation")[0]
        assert citation["id"] == CHUNK_POOL
        assert citation["tenant_id"] == test_tenant.id
        assert citation["project_id"] == test_project.id

    def test_generic_chat_keeps_tenant_metadata_and_identity(
        self, client, auth_headers, db_session, test_tenant, test_project, second_tenant
    ):
        session_id = create_session(client, auth_headers, {"scope_mode": "all_authorized"})
        chunks = [
            *retrieved_chunks(test_tenant.id, test_project.id, test_tenant.name)[:1],
            {
                "id": CHUNK_RUNBOOK,
                "score": 0.85,
                "payload": {
                    "chunk_text": "Globex runbook: MQ lag fix raises consumer pool.",
                    "source_name": "runbooks/globex-mq.md",
                    "source_type": "document",
                    "tenant_id": str(second_tenant.id),
                    "project_id": "0",
                    "tenant_name": second_tenant.name,
                    "metadata": {},
                },
            },
        ]
        graph = graph_running_real_synthesis(chunks, [CHUNK_POOL, CHUNK_RUNBOOK, FORGED])
        with patch("app.api.chat.get_graph", return_value=graph):
            response = client.post(
                "/api/chat",
                json={"message": "MQ lag fix?", "scope_mode": "all_authorized", "session_id": session_id},
                headers=auth_headers,
            )
        assert response.status_code == 200, response.text
        assert not sse_events(response, "error")

        citations = sse_events(response, "citation")
        by_id = {c["id"]: c for c in citations}
        assert set(by_id) == {CHUNK_POOL, CHUNK_RUNBOOK}
        assert by_id[CHUNK_POOL]["tenant_id"] == test_tenant.id
        assert by_id[CHUNK_RUNBOOK]["tenant_id"] == second_tenant.id
        assert by_id[CHUNK_RUNBOOK]["tenant_name"] == second_tenant.name

        message = assistant_message(db_session, session_id)
        assert {c["id"] for c in json.loads(message.citations_json)} == {CHUNK_POOL, CHUNK_RUNBOOK}
        trace = json.loads(message.agent_trace_json)
        assert set(trace["cited_chunk_ids"]) == {CHUNK_POOL, CHUNK_RUNBOOK}
        assert trace["retrieved_chunk_ids"] == [CHUNK_POOL, CHUNK_RUNBOOK]
