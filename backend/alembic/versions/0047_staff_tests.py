"""Tests for the staff in «Обучение» (owner, 10.12.2026)

Revision ID: 0047
Revises: 0046

Safe on the live database: two new empty tables and one empty column in accruals (the day of the fact, for the
«3 в день» norm of the bonuses).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

_TS = lambda: [  # noqa: E731
    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
]


def upgrade() -> None:
    op.add_column("accruals", sa.Column("day", sa.Date, nullable=True))
    op.create_index("ix_accruals_user_kind_day", "accruals", ["user_id", "kind", "day"])
    op.create_table(
        "staff_tests",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("scale", sa.Text, nullable=True),
        sa.Column("role_codes", JSONB, nullable=False, server_default="[]"),
        sa.Column("minutes", sa.Integer, nullable=True),
        sa.Column("is_published", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("variants", JSONB, nullable=False, server_default="[]"),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_TS(),
    )
    op.create_table(
        "staff_test_attempts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("test_id", sa.BigInteger, sa.ForeignKey("staff_tests.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("variant", sa.Integer, nullable=False, server_default="0"),
        sa.Column("answers", JSONB, nullable=False, server_default="{}"),
        sa.Column("marks", JSONB, nullable=False, server_default="{}"),
        sa.Column("auto_score", sa.Integer, nullable=False, server_default="0"),
        sa.Column("score", sa.Integer, nullable=True),
        sa.Column("max_score", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="in_progress"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("comment", sa.Text, nullable=True),
        sa.Column("retake", sa.Boolean, nullable=False, server_default="false"),
        *_TS(),
    )


def downgrade() -> None:
    op.drop_index("ix_accruals_user_kind_day", table_name="accruals")
    op.drop_column("accruals", "day")
    op.drop_table("staff_test_attempts")
    op.drop_table("staff_tests")
