"""«ИИ-помощник» (owner, 23.12.2026): the right assistant.use, given to the owner; other roles get it in «Роли и доступы».

Revision ID: 0076
Revises: 0075
"""
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'assistant', 'use', 'network' FROM roles r WHERE r.code = 'owner'
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'assistant'")
