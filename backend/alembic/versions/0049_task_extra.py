"""Support lessons through a task (owner, 10.12.2026)

Revision ID: 0049
Revises: 0048

Safe on the live database: one empty column in tasks.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("extra", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "extra")
