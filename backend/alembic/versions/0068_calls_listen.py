"""Call recordings only for the administrator (owner, 18.12.2026): a separate right calls.listen

Revision ID: 0068
Revises: 0067

Safe on the live database: adds one row to role_permissions, calls.listen of the network for the owner role.
Other roles lose the «Запись» button; the owner can give the right to a role in «Роли и доступы».
"""
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'calls', 'listen', 'network' FROM roles r WHERE r.code = 'owner'
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'calls'")
