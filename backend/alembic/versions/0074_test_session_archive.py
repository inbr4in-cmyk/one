"""«Удалить» a group test that was held (owner, 22.12.2026): the session is hidden, the pupils' results stay

Revision ID: 0074
Revises: 0073

Safe on the live database: one new empty nullable column. No existing row changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_sessions", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("test_sessions", "archived_at")
