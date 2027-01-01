"""Ads statistics by age group (owner, 12.12.2026)

Revision ID: 0053
Revises: 0052

Safe on the live database: one new empty table; nothing existing is touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ad_age_insights", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True), sa.Column("age", sa.String(16), nullable=False),
        sa.Column("spend", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("impressions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("results", sa.Integer, nullable=False, server_default="0"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("day", "age"))


def downgrade() -> None:
    op.drop_table("ad_age_insights")
