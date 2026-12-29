"""Creatives in «Реклама» (owner's ТЗ 26.12.2026): the library, the ads of each creative, the week's decisions, the
lead's creative, the ad's reach for the frequency.

Revision ID: 0083
Revises: 0082

Safe on the live database: new empty tables and nullable columns.
"""
import sqlalchemy as sa
from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    op.create_table(
        "ad_creatives",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("num", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("old_code", sa.String(255), nullable=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id"), nullable=True),
        sa.Column("audience", sa.String(64), nullable=False, server_default=""),
        sa.Column("hook", sa.Text(), nullable=True),
        sa.Column("text_ru", sa.Text(), nullable=True),
        sa.Column("text_kk", sa.Text(), nullable=True),
        sa.Column("banner_url", sa.String(255), nullable=True),
        sa.Column("banner_key", sa.String(255), nullable=True),
        sa.Column("story_url", sa.String(255), nullable=True),
        sa.Column("story_key", sa.String(255), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("via_ai", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
    )
    op.create_table(
        "ad_creative_ads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ad_id", sa.String(64), nullable=False, unique=True),
        sa.Column("creative_id", sa.Integer(), sa.ForeignKey("ad_creatives.id"), nullable=False),
        sa.Column("how", sa.String(8), nullable=False, server_default="manual"),
        sa.Column("by", sa.Integer(), nullable=True),
        *_ts(),
    )
    op.create_table(
        "ad_creative_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("creative_id", sa.Integer(), sa.ForeignKey("ad_creatives.id"), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("by", sa.Integer(), nullable=True),
        *_ts(),
        sa.UniqueConstraint("creative_id", "week"),
    )
    op.add_column("leads", sa.Column("ad_creative_id", sa.Integer(), nullable=True))
    op.add_column("leads", sa.Column("ad_creative_how", sa.String(8), nullable=True))
    op.create_index("ix_leads_ad_creative_id", "leads", ["ad_creative_id"])
    op.add_column("ad_ad_insights", sa.Column("reach", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("ad_ad_insights", "reach")
    op.drop_index("ix_leads_ad_creative_id", "leads")
    op.drop_column("leads", "ad_creative_how")
    op.drop_column("leads", "ad_creative_id")
    op.drop_table("ad_creative_decisions")
    op.drop_table("ad_creative_ads")
    op.drop_table("ad_creatives")
