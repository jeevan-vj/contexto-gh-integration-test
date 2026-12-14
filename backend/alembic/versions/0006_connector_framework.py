"""connector framework attempts: sync_logs window/checkpoint/counters, connector_sync_errors, prune columns

Revision ID: 0006_connector_framework
Revises: 0005_incident_resolution_session
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


revision = "0006_connector_framework"
down_revision = "0005_incident_resolution_session"
branch_labels = None
depends_on = None

SYNC_LOG_COLUMNS = [
    sa.Column("window_start", sa.DateTime(), nullable=True),
    sa.Column("window_end", sa.DateTime(), nullable=True),
    sa.Column("config_hash", sa.String(length=64), nullable=True),
    sa.Column("checkpoint_json", sa.Text(), nullable=True),
    sa.Column("pending_cursor_json", sa.Text(), nullable=True),
    sa.Column("docs_fetched", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("batches_queued", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("batches_done", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("fetch_completed_at", sa.DateTime(), nullable=True),
]

INSTANCE_COLUMNS = [
    sa.Column("refresh_freq_seconds", sa.Integer(), nullable=True),
    sa.Column("prune_freq_seconds", sa.Integer(), nullable=True),
    sa.Column("last_pruned_at", sa.DateTime(), nullable=True),
]


def _add_missing(inspector, table: str, columns: list[sa.Column]) -> None:
    if table not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns(table)}
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column.copy())


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    _add_missing(inspector, "sync_logs", SYNC_LOG_COLUMNS)
    _add_missing(inspector, "connector_instances", INSTANCE_COLUMNS)

    if "connector_sync_errors" not in inspector.get_table_names():
        op.create_table(
            "connector_sync_errors",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sync_log_id", sa.Integer(), sa.ForeignKey("sync_logs.id", ondelete="CASCADE"), nullable=False),
            sa.Column(
                "connector_instance_id",
                sa.Integer(),
                sa.ForeignKey("connector_instances.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("source_name", sa.String(length=512), nullable=True),
            sa.Column("entity_id", sa.String(length=512), nullable=True),
            sa.Column("message", sa.String(length=1024), nullable=False),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_connector_sync_errors_id", "connector_sync_errors", ["id"])
        op.create_index("ix_connector_sync_errors_sync_log_id", "connector_sync_errors", ["sync_log_id"])
        op.create_index(
            "ix_connector_sync_errors_connector_instance_id", "connector_sync_errors", ["connector_instance_id"]
        )
        op.create_index("ix_connector_sync_errors_tenant_id", "connector_sync_errors", ["tenant_id"])
        op.create_index("ix_connector_sync_errors_entity_id", "connector_sync_errors", ["entity_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "connector_sync_errors" in inspector.get_table_names():
        op.drop_table("connector_sync_errors")
    for table, columns in (("sync_logs", SYNC_LOG_COLUMNS), ("connector_instances", INSTANCE_COLUMNS)):
        if table not in inspector.get_table_names():
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column in columns:
            if column.name in existing:
                op.drop_column(table, column.name)
