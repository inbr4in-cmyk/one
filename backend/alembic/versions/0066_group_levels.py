"""A group's levels one after another (owner, 17.12.2026): «Изменить уровень» after the final

Revision ID: 0066
Revises: 0065

Safe on the live database: a new empty table group_levels. Nothing is changed or removed; the history of the groups
from the owner's list is written later by the job group-levels-preview|fix after the owner's yes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_levels",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("group_id", sa.BigInteger, sa.ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("level_id", sa.BigInteger, sa.ForeignKey("levels.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("started_on", sa.Date, nullable=True),
        sa.Column("finished_on", sa.Date, nullable=True),
        sa.Column("created_by", sa.BigInteger, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("group_levels")
