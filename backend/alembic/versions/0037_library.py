"""«Материалы»: shared folders and files (owner, 03.12.2026)

Revision ID: 0037
Revises: 0036

Safe on the live database: two new empty tables.
"""
import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = lambda: [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),  # noqa: E731
                  sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
                  sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)]
    op.create_table(
        "library_folders",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("parent_id", sa.BigInteger, sa.ForeignKey("library_folders.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        *ts(),
    )
    op.create_table(
        "library_files",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("folder_id", sa.BigInteger, sa.ForeignKey("library_folders.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("ext", sa.String(8), nullable=False),
        sa.Column("size", sa.BigInteger, nullable=False),
        sa.Column("received", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("ready", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("key", sa.String(80), nullable=False, unique=True),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        *ts(),
    )


def downgrade() -> None:
    op.drop_table("library_files")
    op.drop_table("library_folders")
