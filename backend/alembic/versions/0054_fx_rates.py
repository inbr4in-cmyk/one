"""Official tenge rates by day (owner, 12.12.2026: «доллар курс делай онлайн»)

Revision ID: 0054
Revises: 0053

Safe on the live database: one new empty table; nothing existing is touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fx_rates", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True), sa.Column("code", sa.String(8), nullable=False),
        sa.Column("kzt", sa.Numeric(12, 4), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("day", "code"))


def downgrade() -> None:
    op.drop_table("fx_rates")
