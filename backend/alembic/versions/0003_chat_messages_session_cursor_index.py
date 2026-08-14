"""add chat message session cursor index

Revision ID: 0003_chat_messages_session_cursor_index
Revises: 0002_chat_session_scope
Create Date: 2026-08-14
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_chat_messages_session_cursor_index"
down_revision = "0002_chat_session_scope"
branch_labels = None
depends_on = None


INDEX_NAME = "ix_chat_messages_session_created_id"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("chat_messages"):
        return

    index_names = {index["name"] for index in inspector.get_indexes("chat_messages")}
    if INDEX_NAME not in index_names:
        op.create_index(INDEX_NAME, "chat_messages", ["session_id", "created_at", "id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("chat_messages"):
        return

    index_names = {index["name"] for index in inspector.get_indexes("chat_messages")}
    if INDEX_NAME in index_names:
        op.drop_index(INDEX_NAME, table_name="chat_messages")
