"""Signed Jira webhooks index the issue without waiting for the next poll."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import patch

from sqlalchemy.orm import Session, sessionmaker

from app.connectors.crypto import encrypt_auth_data
from app.connectors.delta import build_scoped_sync_payload, get_scoped_sync_state
from app.connectors.syncers.jira import JiraSyncer
from app.models.db import ConnectorInstance, ConnectorSyncItem, Project, Tenant


def _instance(db: Session, project: Project) -> ConnectorInstance:
    cursor = build_scoped_sync_payload(
        scope_cursors={"PAY": datetime(2026, 12, 1, tzinfo=UTC)},
        last_full_snapshot_at=None,
    )
    instance = ConnectorInstance(
        tenant_id=project.tenant_id,
        project_id=project.id,
        connector_id="jira",
        display_name="Jira PAY",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "synthetic-jira-token"}),
        config_json=json.dumps({"base_url": "https://example.test", "projects": ["PAY"]}),
        sync_cursor=cursor,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


def _payload() -> dict:
    return {
        "webhookEvent": "jira:issue_updated",
        "issue": {
            "key": "PAY-12",
            "fields": {
                "summary": "Checkout timeout",
                "description": "The gateway timed out after the retry window.",
                "status": {"name": "In Progress"},
                "assignee": {"displayName": "Synthetic Dev", "accountId": "acc-synthetic"},
                "project": {"key": "PAY"},
                "updated": "2026-12-21T10:15:00.000+0000",
            },
        },
    }


def test_jira_issue_updated_indexes_without_advancing_poll_cursor(db_session: Session, test_engine):
    tenant = Tenant(name="Jira Tenant")
    db_session.add(tenant)
    db_session.flush()
    project = Project(name="Payments", tenant_id=tenant.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    instance = _instance(db_session, project)
    original_cursor = instance.sync_cursor
    syncer = JiraSyncer(instance)

    testing_session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    with patch("app.connectors.syncers.base.ingest_text_content", return_value=2) as ingest, patch(
        "app.connectors.delta.SessionLocal", testing_session
    ):
        result = asyncio.run(syncer.sync_incremental("jira:issue_updated", _payload()))

    assert result.items_synced == 2
    assert result.errors == []
    ingest.assert_called_once()
    kwargs = ingest.call_args.kwargs
    assert kwargs["tenant_id"] == tenant.id
    assert kwargs["project_id"] == project.id
    assert kwargs["source_name"] == "PAY/PAY-12"
    assert kwargs["source_type"] == "jira_issue"
    assert "PAY-12" in kwargs["text"]
    assert "Checkout timeout" in kwargs["text"]

    db_session.refresh(instance)
    assert instance.sync_cursor == original_cursor
    state = get_scoped_sync_state(instance)
    assert state.scope_cursors["PAY"] == datetime(2026, 12, 1)

    from sqlalchemy import select

    item = db_session.scalar(
        select(ConnectorSyncItem).where(
            ConnectorSyncItem.connector_instance_id == instance.id,
            ConnectorSyncItem.source_name == "PAY/PAY-12",
        )
    )
    assert item is not None
    assert item.source_type == "jira_issue"
    assert item.content_hash


def test_unrelated_jira_event_does_not_index(db_session: Session):
    tenant = Tenant(name="Jira Other")
    db_session.add(tenant)
    db_session.flush()
    project = Project(name="Other", tenant_id=tenant.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    syncer = JiraSyncer(_instance(db_session, project))
    with patch("app.connectors.syncers.base.ingest_text_content") as ingest:
        result = asyncio.run(syncer.sync_incremental("jira:issue_deleted", _payload()))
    assert result.items_synced == 0
    ingest.assert_not_called()
