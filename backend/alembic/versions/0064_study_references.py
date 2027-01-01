"""«Справка об обучении»: journal table, student gender and study start date, branch floor, rights (owner's ТЗ, 17.12.2026)

Revision ID: 0064
Revises: 0063

Safe on the live database: a new empty table study_references; new empty columns students.gender, students.study_start,
students.study_start_ok (false), branches.floor (filled «4» for Север and «2» for Янги шахар per the ТЗ); new rights
docs.issue / docs.void for the owner role (network) and docs.issue for «Офис-менеджер» (branch). Nothing is removed.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("students", sa.Column("gender", sa.String(1), nullable=True))
    op.add_column("students", sa.Column("study_start", sa.Date, nullable=True))
    op.add_column("students", sa.Column("study_start_ok", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("branches", sa.Column("floor", sa.String(16), nullable=True))
    op.execute("UPDATE branches SET floor = '4' WHERE lower(trim(name)) = 'север' AND floor IS NULL")
    op.execute("UPDATE branches SET floor = '2' WHERE lower(trim(name)) = 'янги шахар' AND floor IS NULL")
    op.create_table(
        "study_references",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id"), nullable=False, index=True),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id"), nullable=False, index=True),
        sa.Column("number", sa.String(255), nullable=True),
        sa.Column("year", sa.Integer, nullable=True),
        sa.Column("seq", sa.Integer, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="sign"),
        sa.Column("purpose", sa.String(255), nullable=False, server_default="по месту требования"),
        sa.Column("data", JSONB, nullable=False, server_default="{}"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer, nullable=True),
        sa.Column("created_kind", sa.String(16), nullable=False, server_default="staff"),
        sa.Column("scan_path", sa.String(255), nullable=True),
        sa.Column("scan_name", sa.String(255), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(255), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by", sa.Integer, nullable=True),
        sa.Column("task_id", sa.Integer, nullable=True),
        sa.Column("review_note", sa.String(1000), nullable=True),
        sa.Column("issued_by", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("year", "seq", name="study_references_year_seq_key"),
    )
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'docs', a.action, 'network' FROM roles r CROSS JOIN (VALUES ('issue'), ('void')) AS a(action)
        WHERE r.code = 'owner' ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'docs', 'issue', 'branch' FROM roles r WHERE r.code = 'office_manager' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'docs'")
    op.drop_table("study_references")
    op.drop_column("branches", "floor")
    op.drop_column("students", "study_start_ok")
    op.drop_column("students", "study_start")
    op.drop_column("students", "gender")
