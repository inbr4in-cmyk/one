"""Birthday of a staff member (owner, 02.12.2026)

Revision ID: 0033
Revises: 0032

Safe on the live database: one empty column on users.
"""
import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("birth_date", sa.Date, nullable=True))


def downgrade() -> None:
    op.drop_column("users", "birth_date")
