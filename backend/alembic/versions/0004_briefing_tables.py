"""create briefing tables

Revision ID: 0004_briefing_tables
Revises: 0003_chat_messages_session_cursor_index
Create Date: 2026-08-14
"""

from alembic import op
import sqlalchemy as sa


revision = "0004_briefing_tables"
down_revision = "0003_chat_messages_session_cursor_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "user_external_identities" not in tables:
        op.create_table(
            "user_external_identities",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_actor_id", sa.String(length=255), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint(
                "user_id",
                "tenant_id",
                "provider",
                name="uq_user_external_identities_user_tenant_provider",
            ),
        )
        op.create_index("ix_user_external_identities_user_id", "user_external_identities", ["user_id"])
        op.create_index("ix_user_external_identities_tenant_id", "user_external_identities", ["tenant_id"])
        op.create_index("ix_user_external_identities_provider", "user_external_identities", ["provider"])

    if "briefing_definitions" not in tables:
        op.create_table(
            "briefing_definitions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("briefing_type", sa.String(length=32), nullable=False),
            sa.Column("project_ids_json", sa.Text(), nullable=False),
            sa.Column("schedule_time", sa.String(length=5), nullable=False),
            sa.Column("timezone", sa.String(length=64), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("next_run_at", sa.DateTime(), nullable=True),
            sa.Column("last_evidence_cursor_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_briefing_definitions_owner_user_id", "briefing_definitions", ["owner_user_id"])
        op.create_index("ix_briefing_definitions_tenant_id", "briefing_definitions", ["tenant_id"])
        op.create_index("ix_briefing_definitions_briefing_type", "briefing_definitions", ["briefing_type"])
        op.create_index("ix_briefing_definitions_enabled", "briefing_definitions", ["enabled"])
        op.create_index("ix_briefing_definitions_next_run_at", "briefing_definitions", ["next_run_at"])

    if "briefing_runs" not in tables:
        op.create_table(
            "briefing_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "briefing_id",
                sa.Integer(),
                sa.ForeignKey("briefing_definitions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("window_start", sa.DateTime(), nullable=False),
            sa.Column("window_end", sa.DateTime(), nullable=False),
            sa.Column("input_text", sa.Text(), nullable=False),
            sa.Column("output_json", sa.Text(), nullable=True),
            sa.Column("error_message", sa.String(length=1024), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint(
                "briefing_id",
                "window_start",
                "window_end",
                name="uq_briefing_runs_briefing_window",
            ),
        )
        op.create_index("ix_briefing_runs_briefing_id", "briefing_runs", ["briefing_id"])
        op.create_index("ix_briefing_runs_tenant_id", "briefing_runs", ["tenant_id"])
        op.create_index("ix_briefing_runs_owner_user_id", "briefing_runs", ["owner_user_id"])
        op.create_index("ix_briefing_runs_status", "briefing_runs", ["status"])
        op.create_index("ix_briefing_runs_window_start", "briefing_runs", ["window_start"])
        op.create_index("ix_briefing_runs_window_end", "briefing_runs", ["window_end"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "briefing_runs" in tables:
        op.drop_table("briefing_runs")
    if "briefing_definitions" in tables:
        op.drop_table("briefing_definitions")
    if "user_external_identities" in tables:
        op.drop_table("user_external_identities")
