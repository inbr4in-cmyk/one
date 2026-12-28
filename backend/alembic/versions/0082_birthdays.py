"""Birthday greetings (owner's ТЗ 26.12.2026): the lead's birth date and child's name, «Не поздравлять», one case per
person and year.

Revision ID: 0082
Revises: 0081

Safe on the live database: new nullable columns and flags off, one new empty table.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("birth_date", sa.Date(), nullable=True))
    op.add_column("leads", sa.Column("child_name", sa.String(120), nullable=True))
    op.add_column("leads", sa.Column("no_greet", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("students", sa.Column("no_greet", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.create_table(
        "birthday_cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("ref_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("group", sa.String(8), nullable=False),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id"), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("late", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("assignee_id", sa.Integer(), nullable=True),
        sa.Column("recipients", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("chats", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("skip_reason", sa.String(255), nullable=True),
        sa.Column("discount_until", sa.Date(), nullable=True),
        sa.Column("reminded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("kind", "ref_id", "year"),
    )


def downgrade() -> None:
    op.drop_table("birthday_cases")
    op.drop_column("students", "no_greet")
    op.drop_column("leads", "no_greet")
    op.drop_column("leads", "child_name")
    op.drop_column("leads", "birth_date")
