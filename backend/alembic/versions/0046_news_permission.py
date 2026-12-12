"""Own right «Новости и объявления» so the SMM can post (owner, 09.12.2026)

Revision ID: 0046
Revises: 0045

Safe on the live database: only new rows in role_permissions. Every role that could post before
(students.archive) keeps the right with the same scope; the SMM role gets it for all branches.
"""
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

_FREE = "NOT EXISTS (SELECT 1 FROM role_permissions x WHERE x.role_id = {0} AND x.module = 'news' AND x.action = 'edit')"


def upgrade() -> None:
    op.execute(
        "INSERT INTO role_permissions (role_id, module, action, scope) "
        "SELECT p.role_id, 'news', 'edit', p.scope FROM role_permissions p "
        "WHERE p.module = 'students' AND p.action = 'archive' AND " + _FREE.format("p.role_id")
    )
    op.execute(
        "INSERT INTO role_permissions (role_id, module, action, scope) "
        "SELECT r.id, 'news', 'edit', 'network' FROM roles r WHERE r.code = 'smm' AND " + _FREE.format("r.id")
    )


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'news' AND action = 'edit'")
