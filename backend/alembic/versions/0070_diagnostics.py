"""«Диагностика» (owner, 18.12.2026): placement tests for leads and students, one-time links, results with the level

Revision ID: 0070
Revises: 0069

Safe on the live database: one new empty table and rows in role_permissions (diag.view/send for the owner, the
branch admin, the office manager and the methodist). No existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "diagnostics",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("token", sa.String(40), nullable=False, unique=True),
        sa.Column("lead_id", sa.BigInteger(), sa.ForeignKey("leads.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("student_id", sa.BigInteger(), sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("branch_id", sa.BigInteger(), sa.ForeignKey("branches.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(255), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("level_idx", sa.Integer(), nullable=True),
        sa.Column("level_name", sa.String(255), nullable=True),
        sa.Column("level_code", sa.String(255), nullable=True),
        sa.Column("parts", JSONB(), nullable=True),
        sa.Column("topics", JSONB(), nullable=True),
        sa.Column("record", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for action in ("view", "send"):
        op.execute(f"""
            INSERT INTO role_permissions (role_id, module, action, scope)
            SELECT r.id, 'diag', '{action}', CASE WHEN r.code = 'owner' OR r.name ILIKE 'методист%' THEN 'network' ELSE 'branch' END
            FROM roles r WHERE r.code IN ('owner', 'branch_admin', 'office_manager') OR r.name ILIKE 'методист%'
            ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'diag'")
    op.drop_table("diagnostics")
