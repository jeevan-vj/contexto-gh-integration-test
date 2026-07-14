"""API RBAC: members cannot ingest (P6)."""

from sqlalchemy import update

from app.models.db import User, user_tenants
from app.security.rbac import ROLE_MEMBER


def test_member_cannot_upload_document(client, db_session, test_tenant, test_project, test_user, auth_headers):
    db_session.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == test_user.id, user_tenants.c.tenant_id == test_tenant.id)
        .values(role=ROLE_MEMBER)
    )
    db_session.commit()

    response = client.post(
        "/api/ingest/documents",
        headers=auth_headers,
        data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
        files={"file": ("note.txt", b"hello world", "text/plain")},
    )
    assert response.status_code == 403
