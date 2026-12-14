"""Kaspi Pay link per branch: the «Оплатить через Kaspi» button in the mobile app and the parent's cabinet

Revision ID: 0055
Revises: 0054

Safe on the live database: one new empty nullable column; nothing existing is touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("branches", sa.Column("pay_url", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("branches", "pay_url")
