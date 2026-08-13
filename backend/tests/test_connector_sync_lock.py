"""Overlapping connector sync protection (STAB-008)."""

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.models.db import ConnectorInstance, SyncLog, Tenant


@pytest.fixture
def connector_instance(db_session: Session, test_tenant: Tenant) -> ConnectorInstance:
    enc = encrypt_auth_data({"access_token": "test-token", "token_type": "bearer"})
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_id="github",
        display_name="Test GitHub",
        status="active",
        auth_data_encrypted=enc,
        config_json=json.dumps({"repos": ["owner/repo"], "source_types": ["repository"]}),
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)
    return inst


def test_duplicate_sync_returns_conflict(client, auth_headers, connector_instance, db_session):
    db_session.add(
        SyncLog(
            connector_instance_id=connector_instance.id,
            sync_type="full",
            status="running",
            status_message="Running",
            started_at=datetime.now(UTC),
        )
    )
    db_session.commit()

    response = client.post(
        f"/api/connectors/instances/{connector_instance.id}/sync",
        headers=auth_headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Sync already in progress"
