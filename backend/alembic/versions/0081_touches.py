"""«Недожатые» and repeated touches (owner's ТЗ «что взять из Xrox», 26.12.2026): a «Не писать» mark on the lead and the
touch counter state.

Revision ID: 0081
Revises: 0080

Safe on the live database: two new columns, existing rows get «write» and no state.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("no_write", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("leads", sa.Column("touch", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("leads", "touch")
    op.drop_column("leads", "no_write")
