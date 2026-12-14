"""sync_logs.cancel_requested_at: stop signal for running connector attempts

Revision ID: 0008_sync_cancel_requested
Revises: 0007_connector_doc_batches
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


revision = "0008_sync_cancel_requested"
down_revision = "0007_connector_doc_batches"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("sync_logs")}


def upgrade() -> None:
    if "cancel_requested_at" not in _columns():
        op.add_column("sync_logs", sa.Column("cancel_requested_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    if "cancel_requested_at" in _columns():
        with op.batch_alter_table("sync_logs") as batch:
            batch.drop_column("cancel_requested_at")
