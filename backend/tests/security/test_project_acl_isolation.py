"""Project ACL: a member of Project A cannot read Project B."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.context_graph.models import ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.schema import _visible
from app.context_graph.store import InMemoryContextGraphStore
from app.models.db import Project, Tenant, User, user_tenants
from app.security.auth import create_access_token, hash_password
from app.security.query_scope import resolve_query_scope
from app.security.rbac import ROLE_ADMIN, ROLE_MEMBER
from app.vectordb.search import _build_tenant_filter, search_chunks


def _role(db: Session, user: User, tenant: Tenant, role: str) -> None:
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=role)
    )
    db.commit()


def _member(db: Session, *, email: str, tenant: Tenant, role: str) -> User:
    user = User(email=email, hashed_password=hash_password("password123"))
    user.tenants.append(tenant)
    db.add(user)
    db.flush()
    _role(db, user, tenant, role)
    db.refresh(user)
    return user


def _headers(user: User, tenant: Tenant) -> dict[str, str]:
    token = create_access_token(subject=user.email, user_id=user.id, tenant_ids=[tenant.id])
    return {"Authorization": f"Bearer {token}"}


def _principal(user: User, tenant: Tenant, role: str) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "tenant_ids": [tenant.id],
        "tenant_roles": {tenant.id: role},
        "auth_type": "jwt",
    }


def _two_projects(db: Session) -> tuple[Tenant, Project, Project]:
    tenant = Tenant(name="Tenant One")
    db.add(tenant)
    db.flush()
    project_a = Project(name="Project A", tenant_id=tenant.id)
    project_b = Project(name="Project B", tenant_id=tenant.id)
    db.add_all([project_a, project_b])
    db.commit()
    db.refresh(tenant)
    db.refresh(project_a)
    db.refresh(project_b)
    return tenant, project_a, project_b


def _assign(db: Session, user: User, project: Project) -> None:
    from app.models.db import ProjectMember

    db.add(ProjectMember(user_id=user.id, project_id=project.id, tenant_id=project.tenant_id))
    db.commit()


class TestProjectAclIsolation:
    def test_restricted_member_cannot_read_other_project(self, client, db_session: Session):
        tenant, project_a, project_b = _two_projects(db_session)
        user = _member(db_session, email="dev-a@example.test", tenant=tenant, role=ROLE_MEMBER)
        _assign(db_session, user, project_a)
        headers = _headers(user, tenant)

        listed = client.get(f"/api/tenants/{tenant.id}/projects", headers=headers)
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [project_a.id]

        direct = client.get(f"/api/tenants/{tenant.id}/projects/{project_b.id}", headers=headers)
        assert direct.status_code == 403

        allowed = client.get(f"/api/tenants/{tenant.id}/projects/{project_a.id}", headers=headers)
        assert allowed.status_code == 200
        assert allowed.json()["id"] == project_a.id

        with pytest.raises(HTTPException) as exc:
            resolve_query_scope(
                db_session,
                _principal(user, tenant, ROLE_MEMBER),
                tenant_id=tenant.id,
                project_id=project_b.id,
            )
        assert exc.value.status_code == 403

        scope = resolve_query_scope(
            db_session,
            _principal(user, tenant, ROLE_MEMBER),
            tenant_id=tenant.id,
            project_id=project_a.id,
        )
        assert scope.project_id == project_a.id
        assert scope.allowed_project_ids == (project_a.id,)

    def test_admin_sees_every_project_without_membership_rows(self, client, db_session: Session):
        tenant, project_a, project_b = _two_projects(db_session)
        admin = _member(db_session, email="admin@example.test", tenant=tenant, role=ROLE_ADMIN)
        headers = _headers(admin, tenant)

        listed = client.get(f"/api/tenants/{tenant.id}/projects", headers=headers)
        assert listed.status_code == 200
        assert {row["id"] for row in listed.json()} == {project_a.id, project_b.id}

        direct = client.get(f"/api/tenants/{tenant.id}/projects/{project_b.id}", headers=headers)
        assert direct.status_code == 200

        scope = resolve_query_scope(
            db_session,
            _principal(admin, tenant, ROLE_ADMIN),
            tenant_id=tenant.id,
            project_id=project_b.id,
        )
        assert scope.project_id == project_b.id
        assert scope.allowed_project_ids is None

    def test_unassigned_member_keeps_tenant_wide_access(self, client, db_session: Session):
        """Backwards compatible: no project_members rows means the old tenant-wide view."""
        tenant, project_a, project_b = _two_projects(db_session)
        user = _member(db_session, email="legacy@example.test", tenant=tenant, role=ROLE_MEMBER)
        from app.models.db import ProjectMember

        assert db_session.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id)).all() == []
        headers = _headers(user, tenant)

        listed = client.get(f"/api/tenants/{tenant.id}/projects", headers=headers)
        assert listed.status_code == 200
        assert {row["id"] for row in listed.json()} == {project_a.id, project_b.id}

        direct = client.get(f"/api/tenants/{tenant.id}/projects/{project_b.id}", headers=headers)
        assert direct.status_code == 200

    def test_qdrant_filter_drops_other_project_chunks(self):
        from unittest.mock import MagicMock, patch

        tenant_id = 1
        project_a = 10
        project_b = 11
        query_filter = _build_tenant_filter(tenant_id=tenant_id, project_ids=[project_a])
        rendered = str(query_filter)
        assert str(project_a) in rendered
        assert "project_id" in rendered
        assert str(project_b) not in rendered

        client = MagicMock()
        client.query_points.return_value.points = [
            MagicMock(id="a", score=0.9, payload={"tenant_id": "1", "project_id": "10", "chunk_text": "a"}),
            MagicMock(id="b", score=0.8, payload={"tenant_id": "1", "project_id": "11", "chunk_text": "b"}),
        ]
        with patch("app.vectordb.search.get_qdrant_client", return_value=client):
            chunks = search_chunks(
                query_vector=[0.1, 0.2],
                tenant_id=tenant_id,
                project_ids=[project_a],
                limit=5,
                score_threshold=0.0,
            )
        assert [chunk["id"] for chunk in chunks] == ["a"]
        assert all(str(chunk["payload"]["project_id"]) != str(project_b) for chunk in chunks)

    def test_neo4j_visible_predicate_hides_other_project(self):
        predicate = _visible("n")
        assert "$allowed_project_ids" in predicate
        assert "n.project_id IN $allowed_project_ids" in predicate

        store = InMemoryContextGraphStore()
        for project_id, issue, chunk_id in ((10, "PAY-1", "chunk-a"), (11, "PAY-2", "chunk-b")):
            project_source(
                store,
                ProjectSource(
                    tenant_id=1,
                    project_id=project_id,
                    source_name=f"PAY/{issue}",
                    source_type="jira_issue",
                    chunks=[
                        {
                            "id": chunk_id,
                            "payload": {
                                "tenant_id": "1",
                                "project_id": str(project_id),
                                "metadata": {"issue_key": issue},
                            },
                        }
                    ],
                    extra={"issue_key": issue, "status": "Open"},
                    observed_at=datetime(2026, 12, 21, tzinfo=UTC),
                ),
            )

        hits = store.traverse_evidence(
            tenant_id=1,
            project_id=None,
            seed_issue_keys=["PAY-1", "PAY-2"],
            allowed_project_ids=[10],
            as_of=datetime(2026, 12, 21, 1, tzinfo=UTC),
        )
        assert [hit.chunk_id for hit in hits] == ["chunk-a"]
