"""SMM: weekly statistics, competitors and the posts read from Instagram (ТЗ SMM v5 п. 6.3, 15; owner 19.12.2026)

Revision ID: 0072
Revises: 0071

Safe on the live database: three new empty tables and content.view for roles named «таргет…» that lack it
(ТЗ п. 8: the targetologist sees the statistics). No existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    n = [(c, sa.Column(c, sa.Integer(), nullable=True)) for c in ("followers", "posts", "reach", "views", "likes", "comments", "saves", "shares")]
    op.create_table(
        "smm_stats",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("week_start", sa.Date(), nullable=False, index=True),
        sa.Column("platform", sa.String(32), nullable=False),
        *[c for _, c in n],
        sa.Column("auto", JSONB(), nullable=False, server_default="[]"),
        sa.Column("check", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        *_ts(),
        sa.UniqueConstraint("week_start", "platform"),
    )
    op.create_table(
        "smm_competitors",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("report_date", sa.Date(), nullable=False, index=True),
        sa.Column("competitor", sa.String(255), nullable=False),
        sa.Column("news", sa.Text(), nullable=False),
        sa.Column("takeaway", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("trend", sa.String(255), nullable=True),
        sa.Column("unconfirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
    )
    op.create_table(
        "smm_media",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("media_id", sa.String(64), nullable=False, unique=True),
        sa.Column("username", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("permalink", sa.String(500), nullable=True),
        sa.Column("caption", sa.String(300), nullable=True),
        sa.Column("likes", sa.Integer(), nullable=True),
        sa.Column("comments", sa.Integer(), nullable=True),
        *_ts(),
    )
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'content', 'view', 'network' FROM roles r
        WHERE lower(r.name) LIKE '%таргет%' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.drop_table("smm_media")
    op.drop_table("smm_competitors")
    op.drop_table("smm_stats")
