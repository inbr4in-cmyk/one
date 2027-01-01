"""Calls read from the Binotel telephony (owner, 28.11.2026)

Revision ID: 0030
Revises: 0029

Safe on the live database: one new empty table.
"""
import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phone_calls",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("external_id", sa.String(64), nullable=False, unique=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("incoming", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("phone", sa.String(32), nullable=False, server_default=""),
        sa.Column("line", sa.String(255), nullable=True),
        sa.Column("internal", sa.String(255), nullable=True),
        sa.Column("employee", sa.String(255), nullable=True),
        sa.Column("disposition", sa.String(32), nullable=False, server_default=""),
        sa.Column("answered", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("waitsec", sa.Integer, nullable=False, server_default="0"),
        sa.Column("billsec", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lead_id", sa.BigInteger, sa.ForeignKey("leads.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=True),
    )
    op.create_index("ix_phone_calls_lead_id", "phone_calls", ["lead_id"])
    op.create_index("ix_phone_calls_student_id", "phone_calls", ["student_id"])
    op.create_index("ix_phone_calls_started_at", "phone_calls", ["started_at"])


def downgrade() -> None:
    op.drop_table("phone_calls")
