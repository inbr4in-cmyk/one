"""«Это сотрудник»: numbers and chats that never make a lead (owner, 15.12.2026)

Revision ID: 0058
Revises: 0057

Safe on the live database: one new empty table; nothing existing is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_not_leads", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("phone", sa.String(32), nullable=True, index=True),
        sa.Column("contact_id", sa.BigInteger, sa.ForeignKey("external_contacts.id"), nullable=True, index=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("created_by", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def downgrade() -> None:
    op.drop_table("crm_not_leads")
