"""EKR-033 / ADR-0007: task-scoped automatic conversation memory.

Covers the task scope (model + API), the auto-index writer and its gating, strict
task-scoped recall in the retrieve node, and the rank clamp below approved memory.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.agents.retrieval import _boost_resolved_incident_chunks, _search_task_conversation_memory, retrieval_node
from app.api.chat_persistence import TurnIntent, finalize_turn, start_turn
from app.ingestion.chat_ingest import vectorize_conversation_memory
from app.models.db import ChatMessageDB, ChatSession, Task, User
from app.vectordb.search import _build_tenant_filter, search_chunks_by_source

# ---------------------------------------------------------------------------
# Task API + session assignment
# ---------------------------------------------------------------------------


def _create_task(client: TestClient, auth_headers: dict, tenant_id: int, project_id: int | None = None) -> dict:
    resp = client.post(
        "/api/tasks",
        json={"tenant_id": tenant_id, "project_id": project_id, "title": "Checkout timeout"},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_and_list_task(client, auth_headers, test_tenant, test_project):
    task = _create_task(client, auth_headers, test_tenant.id, test_project.id)
    assert task["tenant_id"] == test_tenant.id
    assert task["project_id"] == test_project.id
    assert task["status"] == "open"

    resp = client.get(f"/api/tasks?tenant_id={test_tenant.id}", headers=auth_headers)
    assert resp.status_code == 200
    assert any(t["id"] == task["id"] for t in resp.json())


def test_create_task_cross_tenant_forbidden(client, auth_headers, other_tenant):
    resp = client.post(
        "/api/tasks",
        json={"tenant_id": other_tenant.id, "title": "x"},
        headers=auth_headers,
    )
    assert resp.status_code == 403


def test_create_session_with_task(client, auth_headers, test_tenant, test_project):
    task = _create_task(client, auth_headers, test_tenant.id, test_project.id)
    resp = client.post(
        "/api/sessions",
        json={"tenant_id": test_tenant.id, "project_id": test_project.id, "task_id": task["id"]},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["task_id"] == task["id"]


def test_assign_task_to_session_via_patch(client, auth_headers, test_tenant, test_project):
    task = _create_task(client, auth_headers, test_tenant.id, test_project.id)
    created = client.post(
        "/api/sessions",
        json={"tenant_id": test_tenant.id, "project_id": test_project.id},
        headers=auth_headers,
    ).json()
    assert created["task_id"] is None

    resp = client.patch(
        f"/api/sessions/{created['id']}",
        json={"task_id": task["id"]},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["task_id"] == task["id"]

    # Explicit null clears the task.
    cleared = client.patch(
        f"/api/sessions/{created['id']}",
        json={"task_id": None},
        headers=auth_headers,
    )
    assert cleared.status_code == 200
    assert cleared.json()["task_id"] is None


def test_assign_unknown_task_404(client, auth_headers, test_tenant, test_project):
    created = client.post(
        "/api/sessions",
        json={"tenant_id": test_tenant.id, "project_id": test_project.id},
        headers=auth_headers,
    ).json()
    resp = client.patch(
        f"/api/sessions/{created['id']}",
        json={"task_id": 999999},
        headers=auth_headers,
    )
    assert resp.status_code == 404


def test_generic_session_rejects_task(client, auth_headers, test_tenant, test_project):
    task = _create_task(client, auth_headers, test_tenant.id, test_project.id)
    resp = client.post(
        "/api/sessions",
        json={"scope_mode": "all_authorized", "task_id": task["id"]},
        headers=auth_headers,
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# AC1: auto-index writer + gating
# ---------------------------------------------------------------------------


def _seed_task_session(db: Session, tenant_id: int, project_id: int, user_id: int, task_id: int | None) -> ChatSession:
    session = ChatSession(
        user_id=user_id,
        scope_mode="scoped",
        tenant_id=tenant_id,
        project_id=project_id,
        task_id=task_id,
        title="Checkout timeout",
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    db.add_all(
        [
            ChatMessageDB(session_id=session.id, role="user", content="Why did checkout time out?"),
            ChatMessageDB(
                session_id=session.id,
                role="assistant",
                content="DB pool exhaustion; raise pool_size.",
                status="completed",
            ),
        ]
    )
    db.commit()
    return session


def test_vectorize_conversation_memory_writes_one_chunk(db_session, test_tenant, test_project, test_user):
    task = Task(tenant_id=test_tenant.id, project_id=test_project.id, title="T", created_by_user_id=test_user.id)
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    session = _seed_task_session(db_session, test_tenant.id, test_project.id, test_user.id, task.id)

    fake_llm = MagicMock()
    fake_llm.invoke.return_value = MagicMock(content="Problem: timeout\nProgress: raise pool\nKey Details: SHOP-1")

    test_sessionmaker = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
    with patch("app.ingestion.chat_ingest.SessionLocal", test_sessionmaker), \
         patch("app.ingestion.chat_ingest.get_chat_llm", return_value=fake_llm), \
         patch("app.ingestion.chat_ingest.upsert_chunks", return_value=1) as mock_upsert:
        vectorize_conversation_memory(session.id, test_tenant.id)

    assert mock_upsert.call_count == 1
    kwargs = mock_upsert.call_args.kwargs
    assert kwargs["source_type"] == "conversation_memory"
    assert kwargs["source_name"] == f"conversation_memory_{session.id}"
    assert kwargs["tenant_id"] == test_tenant.id
    assert kwargs["chunks"][0]["metadata"]["task_id"] == task.id


def test_vectorize_conversation_memory_noop_without_task(db_session, test_tenant, test_project, test_user):
    session = _seed_task_session(db_session, test_tenant.id, test_project.id, test_user.id, task_id=None)
    test_sessionmaker = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
    with patch("app.ingestion.chat_ingest.SessionLocal", test_sessionmaker), \
         patch("app.ingestion.chat_ingest.get_chat_llm") as mock_llm, \
         patch("app.ingestion.chat_ingest.upsert_chunks") as mock_upsert:
        vectorize_conversation_memory(session.id, test_tenant.id)
    mock_llm.assert_not_called()
    mock_upsert.assert_not_called()


def test_vectorize_conversation_memory_tenant_mismatch_noop(db_session, test_tenant, test_project, test_user):
    task = Task(tenant_id=test_tenant.id, project_id=test_project.id, title="T", created_by_user_id=test_user.id)
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    session = _seed_task_session(db_session, test_tenant.id, test_project.id, test_user.id, task.id)
    test_sessionmaker = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
    with patch("app.ingestion.chat_ingest.SessionLocal", test_sessionmaker), \
         patch("app.ingestion.chat_ingest.get_chat_llm") as mock_llm, \
         patch("app.ingestion.chat_ingest.upsert_chunks") as mock_upsert:
        vectorize_conversation_memory(session.id, test_tenant.id + 999)
    mock_llm.assert_not_called()
    mock_upsert.assert_not_called()


def _finalize(db: Session, session_id: int, user_id: int, status: str) -> None:
    turn = start_turn(
        db,
        run_id=f"run-{status}-{session_id}",
        session_id=session_id,
        user_id=user_id,
        user_message="hi",
        parent_message_id=None,
        attachments_json=None,
        model_id=None,
        intent=TurnIntent(),
    )
    assert turn is not None
    finalize_turn(turn, status=status, content="answer", confidence=1.0)


def test_finalize_enqueues_only_for_completed_task_session(db_session, test_tenant, test_project, test_user):
    task = Task(tenant_id=test_tenant.id, project_id=test_project.id, title="T", created_by_user_id=test_user.id)
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    task_session = _seed_task_session(db_session, test_tenant.id, test_project.id, test_user.id, task.id)
    untasked = _seed_task_session(db_session, test_tenant.id, test_project.id, test_user.id, task_id=None)

    with patch("app.api.chat_persistence.enqueue_conversation_memory") as mock_enqueue:
        _finalize(db_session, task_session.id, test_user.id, "completed")
        _finalize(db_session, task_session.id, test_user.id, "failed")
        _finalize(db_session, untasked.id, test_user.id, "completed")

    assert mock_enqueue.call_count == 1
    args = mock_enqueue.call_args.args
    assert args == (task_session.id, test_tenant.id)


# ---------------------------------------------------------------------------
# AC3: search filter construction (task scope + exclusion + tenant isolation)
# ---------------------------------------------------------------------------


def test_build_filter_task_and_exclusion():
    flt = _build_tenant_filter(
        tenant_id=7,
        project_id=3,
        source_types=["conversation_memory"],
        task_id=42,
    )
    keys = {c.key for c in flt.must if hasattr(c, "key")}
    assert "tenant_id" in keys
    assert "project_id" in keys
    assert "task_id" in keys

    excl = _build_tenant_filter(tenant_id=7, exclude_source_types=["conversation_memory"])
    assert excl.must_not is not None
    assert any(getattr(c, "key", None) == "source_type" for c in excl.must_not)


def test_build_filter_requires_tenant():
    with pytest.raises(ValueError):
        _build_tenant_filter()


# ---------------------------------------------------------------------------
# AC2: strict task-scoped recall wiring in the retrieve node
# ---------------------------------------------------------------------------


class _SearchRecorder:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return []


def _run_retrieval(state_extra: dict) -> _SearchRecorder:
    recorder = _SearchRecorder()
    embeddings = MagicMock()
    embeddings.embed_query.return_value = [0.1, 0.2, 0.3]
    state = {
        "message": "why did checkout time out",
        "tenant_id": 7,
        "project_id": 3,
        "scope_mode": "scoped",
        "chat_history": [],
        **state_extra,
    }
    with patch("app.agents.retrieval.search_chunks", recorder), \
         patch("app.agents.retrieval.get_embeddings", return_value=embeddings), \
         patch("app.agents.retrieval.filter_chunks_to_authorized", side_effect=lambda c, t: c):
        retrieval_node(state)
    return recorder


def test_general_query_excludes_conversation_memory():
    recorder = _run_retrieval({})
    general = [c for c in recorder.calls if c.get("source_types") != ["conversation_memory"]]
    assert general, "expected at least one general query"
    assert all(c.get("exclude_source_types") == ["conversation_memory"] for c in general)
    # No task scope -> no dedicated conversation_memory query.
    assert not any(c.get("task_id") is not None for c in recorder.calls)


def test_task_scope_adds_dedicated_memory_query():
    recorder = _run_retrieval({"task_id": 42})
    memory_calls = [c for c in recorder.calls if c.get("task_id") == 42]
    assert len(memory_calls) == 1
    assert memory_calls[0]["source_types"] == ["conversation_memory"]


def _memory_hit(session_id, tenant_id, project_id, task_id):
    return {
        "id": str(session_id),
        "score": 0.9,
        "payload": {
            "tenant_id": str(tenant_id),
            "project_id": str(project_id or 0),
            "task_id": str(task_id),
            "source_name": f"conversation_memory_{session_id}",
            "source_type": "conversation_memory",
            "source_url": f"/api/sessions/{session_id}",
            "metadata": {"session_id": session_id, "task_id": task_id, "project_id": project_id},
            "chunk_text": "prior discussion",
        },
    }


@pytest.mark.parametrize("project_bound", [True, False])
def test_ob01_recall_checks_current_membership_in_one_batch(
    db_session, test_tenant, test_project, test_user, other_tenant, project_bound
):
    tenant = test_tenant.id
    project = test_project.id if project_bound else None
    teammate = User(email="teammate@example.org", hashed_password="unused", tenants=[test_tenant])
    first, second = [
        Task(tenant_id=tenant, project_id=project, title=name, created_by_user_id=test_user.id)
        for name in ("first", "second")
    ]
    db_session.add_all([teammate, first, second])
    db_session.commit()
    sessions = [
        ChatSession(user_id=owner.id, tenant_id=tenant, project_id=project, scope_mode="scoped", task_id=first.id)
        for owner in (teammate, test_user, test_user, test_user, test_user, test_user, test_user)
    ]
    db_session.add_all(sessions)
    db_session.commit()
    task = first.id
    hits = [_memory_hit(s.id, tenant, project, task) for s in sessions]
    sessions[1].task_id = second.id
    sessions[2].task_id = None
    db_session.delete(sessions[3])
    sessions[4].project_id = None if project_bound else test_project.id
    sessions[5].tenant_id = other_tenant.id
    db_session.commit()
    for changes in (
        {"metadata": None}, {"task_id": "bogus"}, {"project_id": "42"}, {"tenant_id": "99"},
        {"source_name": "wrong"}, {"source_url": "/api/sessions/999"}, {"source_type": "document"},
        {"metadata": {**hits[0]["payload"]["metadata"], "session_id": True}},
        {"metadata": {**hits[0]["payload"]["metadata"], "task_id": second.id}},
    ):
        hits.append({"id": "invalid", "payload": {**hits[0]["payload"], **changes}})
    with (
        patch("app.agents.retrieval.search_chunks", return_value=hits),
        patch("app.agents.retrieval.SessionLocal", sessionmaker(bind=db_session.get_bind()), create=True),
        patch.object(Session, "scalars", autospec=True, side_effect=Session.scalars) as query,
    ):
        actual = _search_task_conversation_memory(
            query_vector=[0.1], sparse_vector=None, tenant_id=tenant, project_id=project, task_id=task, limit=20
        )
    assert [hit["id"] for hit in actual] == [hits[0]["id"], hits[6]["id"]]
    assert query.call_count == 1


def test_ob01_lookup_failure_drops_only_memory():
    doc = {"id": "doc", "score": 0.8, "payload": {"source_type": "document", "tenant_id": "7",
           "project_id": "3", "source_name": "runbook", "chunk_text": "checkout timeout"}}
    embeddings = MagicMock()
    embeddings.embed_query.return_value = [0.1]

    def search(**kwargs):
        return [_memory_hit(1, 7, 3, 42)] if kwargs.get("task_id") else [doc]

    with (
        patch("app.agents.retrieval.search_chunks", side_effect=search),
        patch("app.agents.retrieval.get_embeddings", return_value=embeddings),
        patch("app.agents.retrieval.SessionLocal", side_effect=OperationalError("", {}, None), create=True),
    ):
        result = retrieval_node({"message": "checkout timeout", "tenant_id": 7, "project_id": 3,
                                 "scope_mode": "scoped", "task_id": 42, "chat_history": []})
    assert [hit["id"] for hit in result["retrieved_chunks"]] == ["doc"]


def test_ob01_generic_chat_never_queries_memory():
    recorder = _run_retrieval({"scope_mode": "all_authorized", "task_id": 42})
    assert recorder.calls and all("task_id" not in call for call in recorder.calls)


def test_ob01_general_tools_exclude_task_memory_by_default():
    flt = _build_tenant_filter(tenant_id=7, exclude_source_types=["email"])
    assert set(flt.must_not[0].match.any) == {"email", "conversation_memory"}
    dedicated = _build_tenant_filter(tenant_id=7, task_id=42, source_types=["conversation_memory"])
    assert not dedicated.must_not


def test_ob01_source_lookup_excludes_task_memory():
    with patch("app.vectordb.search.get_qdrant_client") as factory:
        factory.return_value.scroll.return_value = ([], None)
        search_chunks_by_source(tenant_id=7, project_id=3, source_name="conversation_memory_1")
    flt = factory.return_value.scroll.call_args.kwargs["scroll_filter"]
    assert flt.must_not and flt.must_not[0].key == "source_type"
    assert flt.must_not[0].match.value == "conversation_memory"


# ---------------------------------------------------------------------------
# AC4: approved memory ranks above conversation memory at equal similarity
# ---------------------------------------------------------------------------


def test_resolved_incident_outranks_conversation_memory_at_equal_similarity():
    chunks = [
        {"id": "conv", "score": 0.8, "payload": {"source_type": "conversation_memory", "chunk_text": "x"}},
        {"id": "inc", "score": 0.8, "payload": {"source_type": "resolved_incident", "metadata": {}, "chunk_text": "x"}},
    ]
    ranked = _boost_resolved_incident_chunks(chunks, "checkout timeout")
    assert ranked[0]["id"] == "inc"
    assert ranked[1]["id"] == "conv"
