"""add chat session scope_mode for generic chat

Revision ID: 0002_chat_session_scope
Revises: 0001_index_fingerprint
Create Date: 2026-08-14
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_chat_session_scope"
down_revision = "0001_index_fingerprint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("chat_sessions"):
        return

    columns = {c["name"]: c for c in inspector.get_columns("chat_sessions")}
    if "scope_mode" not in columns:
        op.add_column(
            "chat_sessions",
            sa.Column("scope_mode", sa.String(length=32), nullable=False, server_default="scoped"),
        )
        op.create_index("ix_chat_sessions_scope_mode", "chat_sessions", ["scope_mode"])

    # Allow null tenant_id for all_authorized sessions.
    dialect = bind.dialect.name
    tenant_col = columns.get("tenant_id")
    if tenant_col is not None and not tenant_col.get("nullable", False):
        if dialect == "postgresql":
            op.alter_column("chat_sessions", "tenant_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("chat_sessions"):
        return

    columns = {c["name"] for c in inspector.get_columns("chat_sessions")}
    if "scope_mode" in columns:
        op.drop_index("ix_chat_sessions_scope_mode", table_name="chat_sessions")
        op.drop_column("chat_sessions", "scope_mode")
