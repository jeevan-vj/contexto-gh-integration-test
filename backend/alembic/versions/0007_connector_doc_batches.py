"""connector_doc_batches: staged fetch batches for the connector_index queue

Revision ID: 0007_connector_doc_batches
Revises: 0006_connector_framework
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


revision = "0007_connector_doc_batches"
down_revision = "0006_connector_framework"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "connector_doc_batches" in inspector.get_table_names():
        return
    op.create_table(
        "connector_doc_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sync_log_id", sa.Integer(), sa.ForeignKey("sync_logs.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "connector_instance_id",
            sa.Integer(),
            sa.ForeignKey("connector_instances.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("batch_num", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("sync_log_id", "batch_num", name="uq_connector_doc_batches_attempt_num"),
    )
    op.create_index("ix_connector_doc_batches_id", "connector_doc_batches", ["id"])
    op.create_index("ix_connector_doc_batches_sync_log_id", "connector_doc_batches", ["sync_log_id"])
    op.create_index(
        "ix_connector_doc_batches_connector_instance_id", "connector_doc_batches", ["connector_instance_id"]
    )
    op.create_index("ix_connector_doc_batches_tenant_id", "connector_doc_batches", ["tenant_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "connector_doc_batches" in inspector.get_table_names():
        op.drop_table("connector_doc_batches")
