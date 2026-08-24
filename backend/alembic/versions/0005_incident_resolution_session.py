"""nullable automation FKs + session_id on incident_resolutions

Revision ID: 0005_incident_resolution_session
Revises: 0004_briefing_tables
Create Date: 2026-08-16
"""

from alembic import op
import sqlalchemy as sa


revision = "0005_incident_resolution_session"
down_revision = "0004_briefing_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "incident_resolutions" not in tables:
        op.create_table(
            "incident_resolutions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
            sa.Column("automation_run_id", sa.Integer(), sa.ForeignKey("automation_runs.id", ondelete="CASCADE"), nullable=True),
            sa.Column(
                "connector_instance_id",
                sa.Integer(),
                sa.ForeignKey("connector_instances.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("session_id", sa.Integer(), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("external_issue_key", sa.String(length=128), nullable=False),
            sa.Column("summary_json", sa.Text(), nullable=False),
            sa.Column("approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_incident_resolutions_tenant_id", "incident_resolutions", ["tenant_id"])
        op.create_index("ix_incident_resolutions_project_id", "incident_resolutions", ["project_id"])
        op.create_index("ix_incident_resolutions_session_id", "incident_resolutions", ["session_id"])
    else:
        columns = {column["name"] for column in inspector.get_columns("incident_resolutions")}
        if "session_id" not in columns:
            op.add_column(
                "incident_resolutions",
                sa.Column("session_id", sa.Integer(), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
            )
            op.create_index("ix_incident_resolutions_session_id", "incident_resolutions", ["session_id"])
        if bind.dialect.name == "postgresql":
            op.alter_column("incident_resolutions", "automation_run_id", existing_type=sa.Integer(), nullable=True)
            op.alter_column("incident_resolutions", "connector_instance_id", existing_type=sa.Integer(), nullable=True)

    existing_indexes = {index["name"] for index in inspector.get_indexes("incident_resolutions")} if "incident_resolutions" in tables else set()
    if "uq_incident_resolutions_tenant_session" not in existing_indexes:
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_incident_resolutions_tenant_session "
            "ON incident_resolutions (tenant_id, session_id) WHERE session_id IS NOT NULL"
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "incident_resolutions" not in inspector.get_table_names():
        return
    existing_indexes = {index["name"] for index in inspector.get_indexes("incident_resolutions")}
    if "uq_incident_resolutions_tenant_session" in existing_indexes:
        op.drop_index("uq_incident_resolutions_tenant_session", table_name="incident_resolutions")
    columns = {column["name"] for column in inspector.get_columns("incident_resolutions")}
    if "session_id" in columns:
        op.drop_index("ix_incident_resolutions_session_id", table_name="incident_resolutions")
        op.drop_column("incident_resolutions", "session_id")
