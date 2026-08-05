import json
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.automations.runner import build_automation_query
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


def test_build_automation_query_shapes_jira_issue_payload():
    payload = {
        "action": "created",
        "issue": {
            "key": "OPS-123",
            "fields": {
                "project": {"key": "OPS"},
                "summary": "Checkout API timing out",
                "description": "Latency spikes after deploy",
                "status": {"name": "To Do"},
                "priority": {"name": "High"},
                "reporter": {"displayName": "On Call Engineer"},
                "assignee": {"displayName": "Backend Team"},
            },
        },
    }

    trigger_summary, prompt = build_automation_query("jira:issue_created", payload)

    assert trigger_summary == "jira/OPS/OPS-123/jira:issue_created"
    assert "Event: jira:issue_created" in prompt
    assert "Action: created" in prompt
    assert "Project: OPS" in prompt
    assert "Issue Key: OPS-123" in prompt
    assert "Status: To Do" in prompt
    assert "Priority: High" in prompt
    assert "Reporter: On Call Engineer" in prompt
    assert "Assignee: Backend Team" in prompt
    assert "Issue Summary:\nCheckout API timing out" in prompt
    assert "Issue Description:\nLatency spikes after deploy" in prompt


def test_build_automation_query_jira_falls_back_for_missing_optional_fields():
    payload = {"action": "updated", "issue": {"fields": {"summary": "Intermittent 500"}}}

    trigger_summary, prompt = build_automation_query("jira:issue_updated", payload)

    assert trigger_summary == "jira//UNKNOWN/jira:issue_updated"
    assert "Issue Key: UNKNOWN" in prompt
    assert "Project: " in prompt
    assert "Status: unknown" in prompt
    assert "Priority: unknown" in prompt
    assert "Reporter: unknown" in prompt
    assert "Assignee: unassigned" in prompt
    assert "Issue Summary:\nIntermittent 500" in prompt

