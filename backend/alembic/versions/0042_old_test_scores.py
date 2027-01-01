"""Scores of tests taken before the site, typed in by hand (owner, 05.12.2026)

Revision ID: 0042
Revises: 0041

Safe on the live database: one new empty table.
"""
import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "old_test_scores",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("level_id", sa.BigInteger, sa.ForeignKey("levels.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("number", sa.Integer, nullable=False, server_default="1"),
        sa.Column("score", sa.Integer, nullable=False),
        sa.Column("max_score", sa.Integer, nullable=False, server_default="100"),
        sa.Column("taken_on", sa.Date, nullable=False),
        sa.Column("added_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("old_test_scores")
