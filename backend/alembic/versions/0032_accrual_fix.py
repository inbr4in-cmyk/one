"""A lesson's teacher pay corrected by hand (owner, 30.11.2026)

Revision ID: 0032
Revises: 0031

Safe on the live database: three empty columns on accruals.
"""
import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accruals", sa.Column("fixed_by", sa.Integer, nullable=True))
    op.add_column("accruals", sa.Column("fixed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("accruals", sa.Column("fixed_reason", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("accruals", "fixed_reason")
    op.drop_column("accruals", "fixed_at")
    op.drop_column("accruals", "fixed_by")
