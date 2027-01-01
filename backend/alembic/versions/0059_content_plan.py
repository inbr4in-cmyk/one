"""SMM content plan by week, loaded from Excel; the fact is marked in the programme (owner, 15.12.2026)

Revision ID: 0059
Revises: 0058

Safe on the live database: one new empty table; the roles «owner» and «smm» (view, edit) and «branch_admin» (view) get the new
«content» rights. Nothing existing is changed or removed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_plan_items", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("week_start", sa.Date, nullable=False, index=True), sa.Column("day", sa.Date, nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("time_text", sa.String(32)), sa.Column("account", sa.String(120)),
        sa.Column("format", sa.String(64), nullable=False), sa.Column("qty", sa.Integer, nullable=False, server_default="1"),
        sa.Column("code", sa.String(64), nullable=False), sa.Column("topic", sa.Text, nullable=False),
        sa.Column("coauthor", sa.String(255)), sa.Column("rubric", sa.String(120)), sa.Column("lang", sa.String(16)),
        sa.Column("code_word", sa.String(120)), sa.Column("script", sa.Text), sa.Column("responsible", sa.String(120)),
        sa.Column("status", sa.String(16), nullable=False, server_default="planned"), sa.Column("done_qty", sa.Integer),
        sa.Column("link", sa.String(500)), sa.Column("note", sa.String(500)), sa.Column("marked_by", sa.Integer),
        sa.Column("marked_at", sa.DateTime(timezone=True)), sa.Column("uploaded_by", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'content', a.action, 'network' FROM roles r
        CROSS JOIN (VALUES ('view'), ('edit')) AS a(action)
        WHERE r.code IN ('smm', 'owner')
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'content', 'view', 'branch' FROM roles r WHERE r.code = 'branch_admin'
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'content'")
    op.drop_table("content_plan_items")
