"""Connector RBAC parity tests (STAB-005 / M365-0)."""

import json

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.models.db import ConnectorInstance, Tenant, user_tenants
from app.security.rbac import ROLE_MEMBER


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


def test_member_cannot_create_connector_instance(client, auth_headers, test_tenant, test_user, db_session):
    db_session.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == test_user.id, user_tenants.c.tenant_id == test_tenant.id)
        .values(role=ROLE_MEMBER)
    )
    db_session.commit()

    payload = {
        "connector_id": "sharepoint",
        "tenant_id": test_tenant.id,
        "credentials": {"client_secret": "secret"},
        "config": {"sites": ["https://contoso.sharepoint.com/sites/eng"]},
    }
    response = client.post("/api/connectors/instances", headers=auth_headers, json=payload)
    assert response.status_code == 403


def test_member_cannot_trigger_sync(client, auth_headers, test_user, test_tenant, connector_instance, db_session):
    db_session.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == test_user.id, user_tenants.c.tenant_id == test_tenant.id)
        .values(role=ROLE_MEMBER)
    )
    db_session.commit()

    response = client.post(
        f"/api/connectors/instances/{connector_instance.id}/sync",
        headers=auth_headers,
    )
    assert response.status_code == 403
