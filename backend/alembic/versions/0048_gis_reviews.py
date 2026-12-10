"""Reviews from 2GIS (owner, 10.12.2026)

Revision ID: 0048
Revises: 0047

Safe on the live database: one empty column in branches (the link to the branch's 2GIS card) and one new empty table.
"""
import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("branches", sa.Column("gis_url", sa.String(500), nullable=True))
    op.create_table(
        "gis_reviews",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ext_id", sa.String(64), nullable=False, unique=True),
        sa.Column("author", sa.String(255), nullable=False, server_default=""),
        sa.Column("body", sa.String(20000), nullable=False, server_default=""),
        sa.Column("rating", sa.Integer, nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply", sa.Text, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("handled_by", sa.Integer, nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_gis_reviews_branch_posted", "gis_reviews", ["branch_id", "posted_at"])


def downgrade() -> None:
    op.drop_table("gis_reviews")
    op.drop_column("branches", "gis_url")
