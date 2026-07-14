import json
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.background.tasks.automation import run_automation_background
from app.connectors.crypto import encrypt_auth_data
from app.models.db import Automation, AutomationRun, ConnectorInstance, Tenant


def _seed_automation(db_session: Session, test_tenant: Tenant) -> tuple[ConnectorInstance, Automation]:
    connector = ConnectorInstance(
        tenant_id=test_tenant.id,
        connector_id="github",
        display_name="GitHub",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "gh-token", "token_type": "bearer"}),
        config_json=json.dumps({"repos": ["owner/repo"], "source_types": ["issues"]}),
    )
    db_session.add(connector)
    db_session.commit()
    db_session.refresh(connector)

    automation = Automation(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_instance_id=connector.id,
        name="Issue triage",
        event_type="issues",
        agent_mode="triage",
        enabled=True,
    )
    automation.event_filter = {"action": "opened"}
    db_session.add(automation)
    db_session.commit()
    db_session.refresh(automation)
    return connector, automation


def test_run_automation_persists_completed_run(db_session: Session, test_engine, test_tenant: Tenant):
    _, automation = _seed_automation(db_session, test_tenant)
    payload = {
        "action": "opened",
        "repository": {"full_name": "owner/repo"},
        "issue": {"number": 21, "title": "Checkout outage", "body": "steps", "state": "open"},
    }

    test_session_local = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    graph = MagicMock()
    graph.invoke.return_value = {
        "agent_mode": "triage",
        "mode_summary": {"next_questions": []},
        "final_answer": {"answer": "Likely payment token mismatch", "confidence": 0.7, "citations": []},
        "verification": {"enabled": False, "verdict": "not_enabled", "faithfulness": 1.0},
        "agent_steps": [],
        "node_timings": {"gatekeeper": 1.2},
    }

    with patch("app.background.tasks.automation.SessionLocal", test_session_local), patch(
        "app.background.tasks.automation.get_graph", return_value=graph
    ):
        run_automation_background(automation.id, "issues", payload)

    db_session.expire_all()
    runs = db_session.scalars(select(AutomationRun).where(AutomationRun.automation_id == automation.id)).all()
    assert len(runs) == 1
    assert runs[0].status == "completed"
    assert runs[0].output["final_answer"]["answer"] == "Likely payment token mismatch"


def test_run_automation_marks_failed_on_graph_error(db_session: Session, test_engine, test_tenant: Tenant):
    _, automation = _seed_automation(db_session, test_tenant)
    payload = {
        "action": "opened",
        "repository": {"full_name": "owner/repo"},
        "issue": {"number": 55, "title": "Crash", "body": "oops", "state": "open"},
    }

    test_session_local = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    graph = MagicMock()
    graph.invoke.side_effect = RuntimeError("graph exploded")

    with patch("app.background.tasks.automation.SessionLocal", test_session_local), patch(
        "app.background.tasks.automation.get_graph", return_value=graph
    ):
        with pytest.raises(RuntimeError):
            run_automation_background(automation.id, "issues", payload)

    db_session.expire_all()
    runs = db_session.scalars(select(AutomationRun).where(AutomationRun.automation_id == automation.id)).all()
    assert len(runs) == 1
    assert runs[0].status == "failed"
    assert "graph exploded" in (runs[0].error_message or "")

