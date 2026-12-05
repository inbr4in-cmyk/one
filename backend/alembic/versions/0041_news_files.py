"""Photos and files of a news post (owner, 04.12.2026)

Revision ID: 0041
Revises: 0040

Safe on the live database: one new column with an empty list by default.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("news_posts", sa.Column("files", JSONB, nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("news_posts", "files")
