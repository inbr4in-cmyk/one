"""«Реклама» gets its own right, so a targetologist sees the ads without the school's finances (owner, 17.12.2026)

Revision ID: 0062
Revises: 0061

Safe on the live database: only adds rows to role_permissions. Roles that see finances keep the ads page
(ads.view + ads.sync with the same scope); roles named «Таргетолог» get ads.view + ads.sync of the network.
Nothing is changed or removed.
"""
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT p.role_id, 'ads', a.action, p.scope FROM role_permissions p
        CROSS JOIN (VALUES ('view'), ('sync')) AS a(action)
        WHERE p.module = 'finance' AND p.action = 'view'
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'ads', a.action, 'network' FROM roles r
        CROSS JOIN (VALUES ('view'), ('sync')) AS a(action)
        WHERE lower(r.name) LIKE '%таргет%' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'ads'")
