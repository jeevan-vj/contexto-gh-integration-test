"""add index fingerprint column

Revision ID: 0001_index_fingerprint
Revises:
Create Date: 2026-08-06
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_index_fingerprint"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("tenants")} if inspector.has_table("tenants") else set()
    if "index_fingerprint" not in columns:
        op.add_column("tenants", sa.Column("index_fingerprint", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("tenants")} if inspector.has_table("tenants") else set()
    if "index_fingerprint" in columns:
        op.drop_column("tenants", "index_fingerprint")
