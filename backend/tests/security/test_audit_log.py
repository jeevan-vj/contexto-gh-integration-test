"""Append-only audit log for queries, syncs, webhooks and approvals."""

from __future__ import annotations

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.models.db import Project, Tenant, User, user_tenants
from app.security.auth import create_access_token, hash_password
from app.security.rbac import ROLE_ADMIN, ROLE_MEMBER


def _user(db: Session, tenant: Tenant, email: str, role: str) -> User:
    user = User(email=email, hashed_password=hash_password("password123"))
    user.tenants.append(tenant)
    db.add(user)
    db.flush()
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=role)
    )
    db.commit()
    db.refresh(user)
    return user


def _headers(user: User, tenant: Tenant) -> dict[str, str]:
    token = create_access_token(subject=user.email, user_id=user.id, tenant_ids=[tenant.id])
    return {"Authorization": f"Bearer {token}"}


class TestAuditLog:
    def test_product_events_append_audit_rows(self, db_session: Session, capsys):
        from app.security.audit import (
            INITIATOR_AUTOMATION,
            INITIATOR_PERSON,
            audit_automation_trigger,
            audit_chat_query,
            audit_connector_sync,
            audit_external_write,
            audit_incident_approval,
            audit_webhook,
        )

        tenant = Tenant(name="Audit Tenant")
        db_session.add(tenant)
        db_session.flush()
        project = Project(name="Audit Project", tenant_id=tenant.id)
        db_session.add(project)
        db_session.commit()
        db_session.refresh(tenant)
        db_session.refresh(project)
        person = _user(db_session, tenant, "auditor@example.test", ROLE_MEMBER)

        audit_chat_query(
            db_session,
            actor_id=person.id,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="session-1",
        )
        audit_connector_sync(
            db_session,
            actor_id=person.id,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="7",
            initiator_kind=INITIATOR_PERSON,
        )
        audit_webhook(
            db_session,
            actor_id=7,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="jira:issue_updated",
        )
        audit_automation_trigger(
            db_session,
            actor_id=3,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="3",
        )
        audit_incident_approval(
            db_session,
            actor_id=person.id,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="11",
        )
        audit_external_write(
            db_session,
            actor_id=person.id,
            tenant_id=tenant.id,
            project_id=project.id,
            resource_id="PAY-1",
        )

        rows = db_session.execute(
            text(
                "SELECT action, actor_id, initiator_kind, tenant_id, project_id, resource_type, "
                "resource_id, created_at FROM audit_log ORDER BY id"
            )
        ).all()
        print("AUDIT_ROWS", rows)
        captured = capsys.readouterr()
        assert "AUDIT_ROWS" in captured.out

        actions = [row.action for row in rows]
        assert actions == [
            "chat.query",
            "connector.sync",
            "connector.webhook",
            "automation.trigger",
            "incident.approval",
            "external.write",
        ]
        assert all(row.actor_id is not None for row in rows)
        assert all(row.tenant_id == tenant.id for row in rows)
        assert all(row.project_id == project.id for row in rows)
        assert all(row.created_at is not None for row in rows)
        assert rows[0].initiator_kind == INITIATOR_PERSON
        assert rows[2].initiator_kind == INITIATOR_AUTOMATION
        assert rows[3].initiator_kind == INITIATOR_AUTOMATION

        from app.models.db import AuditLog

        stored = db_session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
        stored[0].action = "tampered"
        raised = False
        try:
            db_session.commit()
        except Exception:
            db_session.rollback()
            raised = True
        assert raised is True
        db_session.expire_all()
        actions_after = db_session.scalars(select(AuditLog.action).order_by(AuditLog.id)).all()
        assert actions_after[0] == "chat.query"
        assert "tampered" not in actions_after

    def test_audit_api_is_read_only_for_admins(self, client, db_session: Session):
        tenant = Tenant(name="Audit API Tenant")
        db_session.add(tenant)
        db_session.commit()
        db_session.refresh(tenant)
        admin = _user(db_session, tenant, "audit-admin@example.test", ROLE_ADMIN)
        member = _user(db_session, tenant, "audit-member@example.test", ROLE_MEMBER)

        denied = client.put("/api/audit", json={"action": "tamper"}, headers=_headers(admin, tenant))
        assert denied.status_code == 405
        deleted = client.delete("/api/audit", headers=_headers(admin, tenant))
        assert deleted.status_code == 405

        member_get = client.get(f"/api/audit?tenant_id={tenant.id}", headers=_headers(member, tenant))
        assert member_get.status_code == 403

        admin_get = client.get(f"/api/audit?tenant_id={tenant.id}", headers=_headers(admin, tenant))
        assert admin_get.status_code == 200
        assert admin_get.json()["items"] == []
