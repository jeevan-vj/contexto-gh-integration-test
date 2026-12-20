"""tasks table + chat_sessions.task_id (ADR-0007)

Revision ID: 0010_tasks
Revises: 0009_chat_message_run_status
Create Date: 2026-12-19
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_tasks"
down_revision = "0009_chat_message_run_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "tasks" not in tables:
        op.create_table(
            "tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=False, server_default="New Task"),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_tasks_tenant_id", "tasks", ["tenant_id"])
        op.create_index("ix_tasks_project_id", "tasks", ["project_id"])
        op.create_index("ix_tasks_status", "tasks", ["status"])
        op.create_index("ix_tasks_created_by_user_id", "tasks", ["created_by_user_id"])

    if "chat_sessions" in tables:
        columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
        if "task_id" not in columns:
            op.add_column(
                "chat_sessions",
                sa.Column(
                    "task_id",
                    sa.Integer(),
                    sa.ForeignKey("tasks.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            )
            op.create_index("ix_chat_sessions_task_id", "chat_sessions", ["task_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "chat_sessions" in tables:
        columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
        if "task_id" in columns:
            existing_indexes = {index["name"] for index in inspector.get_indexes("chat_sessions")}
            if "ix_chat_sessions_task_id" in existing_indexes:
                op.drop_index("ix_chat_sessions_task_id", table_name="chat_sessions")
            op.drop_column("chat_sessions", "task_id")

    if "tasks" in tables:
        op.drop_table("tasks")
