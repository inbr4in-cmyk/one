"""Sales plan by week and branch (owner's ТЗ, 08.12.2026)

Revision ID: 0051
Revises: 0050

Safe on the live database: three new empty tables; nothing existing is touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def _base():
    return [sa.Column("id", sa.BigInteger, primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id"), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "sales_plan", *_base(),
        sa.Column("week_start", sa.Date, nullable=False, index=True), sa.Column("week_end", sa.Date, nullable=False),
        sa.Column("leads_plan", sa.Integer, nullable=False, server_default="0"),
        sa.Column("trial_booked_plan", sa.Integer, nullable=False, server_default="0"),
        sa.Column("trial_visited_plan", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sales_plan", sa.Integer, nullable=False, server_default="0"),
        sa.Column("students_target", sa.Integer, nullable=True),
        sa.Column("source", sa.String(8), nullable=False, server_default="manual"),
        sa.Column("comment", sa.String(255), nullable=True), sa.Column("updated_by", sa.Integer, nullable=True),
        sa.UniqueConstraint("branch_id", "week_start"))
    op.create_table(
        "sales_plan_norm", *_base(),
        sa.Column("valid_from", sa.Date, nullable=False),
        sa.Column("leads", sa.Integer, nullable=False, server_default="0"),
        sa.Column("trial_booked", sa.Integer, nullable=False, server_default="0"),
        sa.Column("trial_visited", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sales", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sales_manager_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("office_manager_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_by", sa.Integer, nullable=True),
        sa.UniqueConstraint("branch_id", "valid_from"))
    op.create_table(
        "sales_plan_students", *_base(),
        sa.Column("week_start", sa.Date, nullable=False), sa.Column("students", sa.Integer, nullable=False),
        sa.UniqueConstraint("branch_id", "week_start"))


def downgrade() -> None:
    op.drop_table("sales_plan_students")
    op.drop_table("sales_plan_norm")
    op.drop_table("sales_plan")
