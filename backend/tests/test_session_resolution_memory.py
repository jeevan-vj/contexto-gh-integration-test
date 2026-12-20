import json
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.db import ChatMessageDB, ChatSession, IncidentResolution, Project, Tenant, User


def _seed_scoped_session(
    db_session: Session,
    tenant: Tenant,
    project: Project,
    user: User,
    *,
    generic: bool = False,
    foreign_tenant: Tenant | None = None,
) -> ChatSession:
    owner_tenant = foreign_tenant or tenant
    session = ChatSession(
        user_id=user.id,
        scope_mode="all_authorized" if generic else "scoped",
        tenant_id=None if generic else owner_tenant.id,
        project_id=None if generic else project.id,
        title="Checkout outage",
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    db_session.add_all(
        [
            ChatMessageDB(
                session_id=session.id,
                role="user",
                content="Why did SHOP-2201 checkout timeout again?",
            ),
            ChatMessageDB(
                session_id=session.id,
                role="assistant",
                content="DB pool exhaustion. Raise pool_size and retry.",
                citations_json=json.dumps(
                    [
                        {
                            "id": "chunk-shop-2201",
                            "source_name": "SHOP-2201-checkout-timeout.md",
                            "source_type": "document",
                            "snippet": "pool_size too low under flash traffic",
                        }
                    ]
                ),
                agent_trace_json=json.dumps(
                    {
                        "agent_mode": "root_cause",
                        "mode_summary": {
                            "root_causes": [{"title": "DB pool saturation"}],
                            "fix_steps": [{"title": "Raise pool_size to 20"}],
                            "environment": "checkout-prod",
                            "symptoms": ["gateway timeout", "pool wait"],
                        },
                        "verification": {"passed": True},
                        "evidence_chunk_ids": ["chunk-shop-2201"],
                    }
                ),
            ),
        ]
    )
    db_session.commit()
    return session


def test_incident_draft_ignores_interrupted_answers(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    db_session.add_all(
        [
            ChatMessageDB(session_id=session.id, role="user", content="Did SHOP-9999 cause it?"),
            ChatMessageDB(
                session_id=session.id,
                role="assistant",
                content="SHOP-9999 half answer",
                status="interrupted",
                agent_trace_json=json.dumps({"mode_summary": {"environment": "wrong-env"}}),
            ),
        ]
    )
    db_session.commit()

    payload = client.post(f"/api/incident-memory/sessions/{session.id}/draft", headers=auth_headers).json()

    assert payload["environment"] == "checkout-prod"
    assert "half answer" not in json.dumps(payload)


def test_draft_requires_auth(client: TestClient, db_session: Session, test_tenant: Tenant, test_project: Project, test_user: User):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    response = client.post(f"/api/incident-memory/sessions/{session.id}/draft")
    assert response.status_code == 401


def test_draft_forbidden_for_foreign_tenant(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
    other_tenant: Tenant,
):
    session = _seed_scoped_session(
        db_session, test_tenant, test_project, test_user, foreign_tenant=other_tenant
    )
    response = client.post(f"/api/incident-memory/sessions/{session.id}/draft", headers=auth_headers)
    assert response.status_code == 403


def test_draft_rejects_generic_session(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user, generic=True)
    response = client.post(f"/api/incident-memory/sessions/{session.id}/draft", headers=auth_headers)
    assert response.status_code == 422


def test_draft_returns_editable_fields_without_upsert(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    with patch("app.api.incident_memory.upsert_chunks") as mock_upsert:
        response = client.post(f"/api/incident-memory/sessions/{session.id}/draft", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["issue_key"] == "SHOP-2201"
    assert payload["problem"]
    assert payload["environment"] == "checkout-prod"
    assert payload["root_causes"][0]["title"] == "DB pool saturation"
    assert payload["fix_steps"][0]["title"] == "Raise pool_size to 20"
    assert payload["evidence_chunk_ids"] == ["chunk-shop-2201"]
    assert payload["citations"][0]["id"] == "chunk-shop-2201"
    assert payload["verification"]["passed"] is True
    mock_upsert.assert_not_called()
    db_session.refresh(session)
    assert session.in_memory is False
    assert db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session.id)) is None


def test_approve_writes_resolution_and_enqueues_projection(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    draft = client.post(f"/api/incident-memory/sessions/{session.id}/draft", headers=auth_headers).json()
    draft["problem"] = "Edited problem statement"
    with (
        patch("app.api.incident_memory.upsert_chunks", return_value=1) as mock_upsert,
        patch("app.api.incident_memory.enqueue_context_graph_projection") as mock_proj,
    ):
        response = client.post(
            f"/api/incident-memory/sessions/{session.id}/approve",
            headers=auth_headers,
            json=draft,
        )

    assert response.status_code == 200
    body = response.json()
    incident = db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session.id))
    assert incident is not None
    assert incident.automation_run_id is None
    assert incident.connector_instance_id is None
    assert incident.external_issue_key == "SHOP-2201"
    assert incident.summary["problem"] == "Edited problem statement"
    assert incident.summary["evidence_chunk_ids"] == ["chunk-shop-2201"]
    db_session.refresh(session)
    assert session.is_resolved is True
    assert session.in_memory is True
    assert body["source_name"] == f"resolved_incident_{incident.id}"
    assert body["in_memory"] is True
    mock_upsert.assert_called_once()
    kwargs = mock_upsert.call_args.kwargs
    assert kwargs["source_type"] == "resolved_incident"
    assert kwargs["source_name"] == f"resolved_incident_{incident.id}"
    mock_proj.assert_called_once()
    assert mock_proj.call_args.kwargs["source_type"] == "resolved_incident"


def test_reapprove_is_idempotent(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    with (
        patch("app.api.incident_memory.upsert_chunks", return_value=1),
        patch("app.api.incident_memory.enqueue_context_graph_projection"),
    ):
        first = client.post(f"/api/incident-memory/sessions/{session.id}/approve", headers=auth_headers, json={})
        second = client.post(f"/api/incident-memory/sessions/{session.id}/approve", headers=auth_headers, json={})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    rows = db_session.scalars(select(IncidentResolution).where(IncidentResolution.session_id == session.id)).all()
    assert len(rows) == 1


def test_patch_resolve_does_not_auto_index(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    session = _seed_scoped_session(db_session, test_tenant, test_project, test_user)
    with patch("app.ingestion.chat_ingest.vectorize_resolved_chat") as mock_vectorize:
        response = client.patch(
            f"/api/sessions/{session.id}",
            headers=auth_headers,
            json={"is_resolved": True},
        )

    assert response.status_code == 200
    assert response.json()["is_resolved"] is True
    assert response.json()["in_memory"] is False
    mock_vectorize.assert_not_called()
    db_session.refresh(session)
    assert session.in_memory is False
    assert db_session.scalar(select(IncidentResolution).where(IncidentResolution.session_id == session.id)) is None
