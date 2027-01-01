"""Incoming messages with a long media link were lost (prod, 03.12.2026)

Revision ID: 0038
Revises: 0037

Safe on the live database: two varchar(255) columns become text, no data changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("external_messages", "media_url", type_=sa.Text(), existing_nullable=True)
    op.alter_column("external_messages", "error", type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    op.execute("UPDATE external_messages SET media_url = left(media_url, 255), error = left(error, 255)")
    op.alter_column("external_messages", "media_url", type_=sa.String(255), existing_nullable=True)
    op.alter_column("external_messages", "error", type_=sa.String(255), existing_nullable=True)
