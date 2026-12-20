"""chat_messages.status and run_id for durable chat turns (STREAM-004)

Revision ID: 0009_chat_message_run_status
Revises: 0008_sync_cancel_requested
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa


revision = "0009_chat_message_run_status"
down_revision = "0008_sync_cancel_requested"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "chat_messages" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    if "status" not in columns:
        op.add_column(
            "chat_messages",
            sa.Column("status", sa.String(length=16), nullable=False, server_default="completed"),
        )
    if "run_id" not in columns:
        op.add_column("chat_messages", sa.Column("run_id", sa.String(length=36), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("chat_messages")}
    if "ix_chat_messages_run_id" not in indexes:
        op.create_index("ix_chat_messages_run_id", "chat_messages", ["run_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "chat_messages" not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes("chat_messages")}
    if "ix_chat_messages_run_id" in indexes:
        op.drop_index("ix_chat_messages_run_id", table_name="chat_messages")
    columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    if "run_id" in columns:
        op.drop_column("chat_messages", "run_id")
    if "status" in columns:
        op.drop_column("chat_messages", "status")
