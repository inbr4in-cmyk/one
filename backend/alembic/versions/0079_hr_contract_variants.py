"""HR documents: the labour-contract blank chosen for the position (owner's hiring files 26.12.2026).

Revision ID: 0079
Revises: 0078

Safe on the live database: one new nullable column, no row changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hr_documents", sa.Column("template", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("hr_documents", "template")
