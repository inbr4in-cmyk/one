"""hh.kz (owner 27.12.2026, ТЗ «Найм» §12): a vacancy linked to its hh.kz vacancy, a candidate from an hh.kz response.

Revision ID: 0080
Revises: 0079

Safe on the live database: three new nullable columns and one index, no row changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hire_vacancies", sa.Column("hh_id", sa.String(20), nullable=True))
    op.add_column("hire_candidates", sa.Column("hh_negotiation_id", sa.String(40), nullable=True))
    op.add_column("hire_candidates", sa.Column("hh_resume_id", sa.String(64), nullable=True))
    op.create_index("ix_hire_candidates_hh_negotiation_id", "hire_candidates", ["hh_negotiation_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_hire_candidates_hh_negotiation_id", "hire_candidates")
    op.drop_column("hire_candidates", "hh_resume_id")
    op.drop_column("hire_candidates", "hh_negotiation_id")
    op.drop_column("hire_vacancies", "hh_id")
