"""Targetologist's report in «Реклама» (owner's ТЗ, 20.12.2026): the lead's ad campaign, the school's data of a campaign
(branch, greeting code, notes) and comments to the days

Revision ID: 0075
Revises: 0074

Safe on the live database: two new empty nullable columns and two new empty tables. No existing row changes; the
tables of the Meta integration are not touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("ad_campaign_id", sa.String(64), nullable=True))
    op.add_column("leads", sa.Column("ad_campaign_how", sa.String(8), nullable=True))
    op.create_table(
        "ad_campaigns",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("campaign_id", sa.String(64), nullable=False, unique=True),
        sa.Column("branch_id", sa.Integer, sa.ForeignKey("branches.id"), nullable=True),
        sa.Column("code", sa.String(32), nullable=True, unique=True),
        sa.Column("goal", sa.Text, nullable=True),
        sa.Column("creative", sa.Text, nullable=True),
        sa.Column("budget", sa.Integer, nullable=True),
        sa.Column("decision", sa.Text, nullable=True),
        sa.Column("updated_by", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "ad_day_notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("branch_id", sa.Integer, nullable=False, server_default="0"),
        sa.Column("campaign_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("text", sa.String(2000), nullable=False),
        sa.Column("updated_by", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("day", "branch_id", "campaign_id"),
    )


def downgrade() -> None:
    op.drop_table("ad_day_notes")
    op.drop_table("ad_campaigns")
    op.drop_column("leads", "ad_campaign_how")
    op.drop_column("leads", "ad_campaign_id")
