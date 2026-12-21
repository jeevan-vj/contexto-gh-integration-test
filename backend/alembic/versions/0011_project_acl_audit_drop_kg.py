"""project_members, append-only audit_log, drop Postgres LLM KG tables

Revision ID: 0011_project_acl_audit
Revises: 0010_tasks
Create Date: 2026-12-21
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_project_acl_audit"
down_revision = "0010_tasks"
branch_labels = None
depends_on = None


def _install_audit_triggers(bind) -> None:
    if "audit_log" not in set(sa.inspect(bind).get_table_names()):
        return
    if bind.dialect.name == "sqlite":
        statements = (
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END",
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END",
        )
    elif bind.dialect.name == "postgresql":
        statements = (
            "CREATE OR REPLACE FUNCTION audit_log_reject_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql",
            "DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log",
            "CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log "
            "FOR EACH ROW EXECUTE FUNCTION audit_log_reject_mutation()",
            "DROP TRIGGER IF EXISTS audit_log_no_delete ON audit_log",
            "CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log "
            "FOR EACH ROW EXECUTE FUNCTION audit_log_reject_mutation()",
        )
    else:
        return
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "project_members" not in tables:
        op.create_table(
            "project_members",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("user_id", "project_id", name="uq_project_members_user_project"),
        )
        op.create_index("ix_project_members_user_id", "project_members", ["user_id"])
        op.create_index("ix_project_members_project_id", "project_members", ["project_id"])
        op.create_index("ix_project_members_tenant_id", "project_members", ["tenant_id"])

    if "audit_log" not in tables:
        op.create_table(
            "audit_log",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("actor_id", sa.Integer(), nullable=True),
            sa.Column("initiator_kind", sa.String(length=16), nullable=False),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=True),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("resource_type", sa.String(length=64), nullable=True),
            sa.Column("resource_id", sa.String(length=255), nullable=True),
            sa.Column("metadata", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_audit_log_actor_id", "audit_log", ["actor_id"])
        op.create_index("ix_audit_log_action", "audit_log", ["action"])
        op.create_index("ix_audit_log_tenant_id", "audit_log", ["tenant_id"])
        op.create_index("ix_audit_log_project_id", "audit_log", ["project_id"])

    _install_audit_triggers(bind)

    # Legacy Postgres LLM KG. Neo4j context graph is unchanged.
    for name in ("kg_entity_chunks", "kg_relations", "kg_entities"):
        if name in tables:
            op.drop_table(name)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "audit_log" in tables:
        op.drop_table("audit_log")
    if bind.dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS audit_log_reject_mutation()")
    if "project_members" in tables:
        op.drop_table("project_members")

    if "kg_entities" not in tables:
        op.create_table(
            "kg_entities",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(length=512), nullable=False),
            sa.Column("type", sa.String(length=64), nullable=False),
            sa.Column("canonical_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    if "kg_relations" not in tables:
        op.create_table(
            "kg_relations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("source_entity_id", sa.Integer(), sa.ForeignKey("kg_entities.id", ondelete="CASCADE"), nullable=False),
            sa.Column("target_entity_id", sa.Integer(), sa.ForeignKey("kg_entities.id", ondelete="CASCADE"), nullable=False),
            sa.Column("relation_type", sa.String(length=128), nullable=False),
            sa.Column("source_chunk_id", sa.String(length=64), nullable=False),
            sa.Column("source_name", sa.String(length=255), nullable=False),
            sa.Column("source_type", sa.String(length=32), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    if "kg_entity_chunks" not in tables:
        op.create_table(
            "kg_entity_chunks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("entity_id", sa.Integer(), sa.ForeignKey("kg_entities.id", ondelete="CASCADE"), nullable=False),
            sa.Column("chunk_id", sa.String(length=64), nullable=False),
            sa.Column("source_name", sa.String(length=255), nullable=False),
            sa.Column("source_type", sa.String(length=32), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
