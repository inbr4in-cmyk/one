"""Methodist dashboard: parent feedback and the methodist's marks (owner's ТЗ, 15.12.2026)

Revision ID: 0060
Revises: 0059

Safe on the live database: two new empty tables; roles named «Методист» get «methodist» view + edit, the owner too.
Nothing existing is changed or removed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "parent_feedback", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("teacher_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("given_on", sa.Date, nullable=False, index=True), sa.Column("method", sa.String(16), nullable=False),
        sa.Column("text", sa.String(2000), nullable=False), *_ts())
    op.create_table(
        "methodist_marks", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("ref", sa.String(32), nullable=False), sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("decision", sa.String(32)), sa.Column("due_on", sa.Date), sa.Column("comment", sa.String(1000)),
        sa.Column("updated_by", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")), *_ts(),
        sa.UniqueConstraint("kind", "student_id", "ref"))
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'methodist', a.action, 'network' FROM roles r
        CROSS JOIN (VALUES ('view'), ('edit')) AS a(action)
        WHERE lower(r.name) LIKE '%методист%' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'methodist', a.action, 'network' FROM roles r
        CROSS JOIN (VALUES ('view'), ('edit')) AS a(action) WHERE r.code = 'owner'
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'methodist'")
    op.drop_table("methodist_marks")
    op.drop_table("parent_feedback")
