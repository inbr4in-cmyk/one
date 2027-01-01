"""Tests in two days and for chosen students; a short leave does not annul (owner, 18.12.2026)

Revision ID: 0069
Revises: 0068

Safe on the live database: only new nullable columns (and two counters with default 0). Nothing is changed or removed.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_sessions", sa.Column("part_ids", JSONB(), nullable=True))  # the stages of this day; empty = the whole test
    op.add_column("test_sessions", sa.Column("student_ids", JSONB(), nullable=True))  # chosen students; empty = the whole group
    op.add_column("attempts", sa.Column("session_ids", JSONB(), nullable=True))  # every session (day) the attempt was taken in
    op.add_column("attempts", sa.Column("parts_done", JSONB(), nullable=True))  # the stages already closed
    op.add_column("attempts", sa.Column("left_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("attempts", sa.Column("leaves", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    for c in ("leaves", "left_at", "parts_done", "session_ids"):
        op.drop_column("attempts", c)
    op.drop_column("test_sessions", "student_ids")
    op.drop_column("test_sessions", "part_ids")
