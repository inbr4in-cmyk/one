"""Certificates also for Final Tests typed in by hand (owner, 18.12.2026)

Revision ID: 0067
Revises: 0066

Safe on the live database: certificates.attempt_id may be empty and a new empty column old_score_id points to the
hand-typed result. No row is changed or removed; certificates for old results are made later by the job
certificates-preview|fix after the owner's yes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("certificates", "attempt_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("certificates", sa.Column("old_score_id", sa.Integer(), sa.ForeignKey("old_test_scores.id", ondelete="RESTRICT"), nullable=True))
    op.create_index("ix_certificates_old_score_id", "certificates", ["old_score_id"])


def downgrade() -> None:
    op.drop_index("ix_certificates_old_score_id", "certificates")
    op.drop_column("certificates", "old_score_id")
    op.alter_column("certificates", "attempt_id", existing_type=sa.Integer(), nullable=False)
