"""Ads statistics of each ad (video) of a campaign by day; Speaking Club topic plan and fact (owner, 14.12.2026)

Revision ID: 0056
Revises: 0055

Safe on the live database: one new empty table and three empty nullable columns of lessons; nothing existing is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ad_ad_insights", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True), sa.Column("ad_id", sa.String(64), nullable=False),
        sa.Column("ad_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("adset_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("campaign_id", sa.String(64), nullable=False, index=True),
        sa.Column("spend", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("impressions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("link_clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("results", sa.Integer, nullable=False, server_default="0"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("day", "ad_id"))
    op.add_column("lessons", sa.Column("plan_topic", sa.String(255), nullable=True))
    op.add_column("lessons", sa.Column("on_plan", sa.Boolean, nullable=True))
    op.add_column("lessons", sa.Column("off_plan_note", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("lessons", "off_plan_note")
    op.drop_column("lessons", "on_plan")
    op.drop_column("lessons", "plan_topic")
    op.drop_table("ad_ad_insights")
