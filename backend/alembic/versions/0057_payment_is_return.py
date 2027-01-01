"""A course payment of a student who had left or finished: a returned student (owner, 15.12.2026)

Revision ID: 0057
Revises: 0056

Safe on the live database: one new column with a default false; nothing existing is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("is_return", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("payments", "is_return")
