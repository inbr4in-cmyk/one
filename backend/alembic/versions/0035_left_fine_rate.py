"""Rate of the teacher's fine for a student who left (owner, 03.12.2026)

Revision ID: 0035
Revises: 0034

Safe on the live database: one new row in rate_settings, nothing else.
"""
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO rate_settings (key, value, effective_from) SELECT 'teacher_student_left_fine', 500, DATE '2026-11-01' "
        "WHERE NOT EXISTS (SELECT 1 FROM rate_settings WHERE key = 'teacher_student_left_fine')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM rate_settings WHERE key = 'teacher_student_left_fine'")
