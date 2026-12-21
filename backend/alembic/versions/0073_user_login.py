"""Login for a student without his own phone (owner, 21.12.2026)

Revision ID: 0073
Revises: 0072

Safe on the live database: one new empty nullable column with a unique index. No existing row changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("login", sa.String(64), nullable=True))
    op.create_index("ix_users_login", "users", ["login"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_login", table_name="users")
    op.drop_column("users", "login")
