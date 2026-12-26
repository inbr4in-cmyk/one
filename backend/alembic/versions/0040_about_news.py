"""«О нас» (Word files as pages) and «Новости и объявления» (owner, 04.12.2026)

Revision ID: 0040
Revises: 0039

Safe on the live database: two new empty tables.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = lambda: [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),  # noqa: E731
                  sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
                  sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)]
    op.create_table(
        "about_docs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("file_name", sa.String(200), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("blocks", JSONB, nullable=False),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        *ts(),
    )
    op.create_table(
        "news_posts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False, server_default="news"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("audience", sa.String(16), nullable=False, server_default="all"),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("author_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        *ts(),
    )


def downgrade() -> None:
    op.drop_table("news_posts")
    op.drop_table("about_docs")
