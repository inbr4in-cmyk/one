"""Blocking a user in chats (App Store guideline 1.2, 02.12.2026)

Revision ID: 0034
Revises: 0033

Safe on the live database: one new empty table.
"""
import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_blocks",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("blocked_user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "blocked_user_id"),
    )
    op.create_index("ix_chat_blocks_user_id", "chat_blocks", ["user_id"])
    op.create_index("ix_chat_blocks_blocked_user_id", "chat_blocks", ["blocked_user_id"])


def downgrade() -> None:
    op.drop_table("chat_blocks")
