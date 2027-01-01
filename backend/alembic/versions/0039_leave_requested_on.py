"""The day a student is said to have left, written with the request to the methodist (owner, 04.12.2026)

Revision ID: 0039
Revises: 0038

Safe on the live database: one new empty column.
"""
import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("students", sa.Column("leave_requested_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("students", "leave_requested_on")
