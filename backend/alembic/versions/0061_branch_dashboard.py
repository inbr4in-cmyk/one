"""Branch admin's dashboard: the day a client promised to pay after the trial; rights (owner's ТЗ, 17.12.2026)

Revision ID: 0061
Revises: 0060

Safe on the live database: one new empty column leads.buy_on; «branchdash» rights: branch admins view + edit of their
branch, the owner view + edit of the network, roles named «Методист» view of the network. Nothing is changed or removed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("buy_on", sa.Date, nullable=True))
    op.create_index("leads_buy_on_ix", "leads", ["buy_on"])
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'branchdash', a.action, CASE WHEN r.code = 'owner' THEN 'network' ELSE 'branch' END FROM roles r
        CROSS JOIN (VALUES ('view'), ('edit')) AS a(action)
        WHERE r.code IN ('owner', 'branch_admin') AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'branchdash', 'view', 'network' FROM roles r
        WHERE lower(r.name) LIKE '%методист%' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'branchdash'")
    op.drop_index("leads_buy_on_ix", "leads")
    op.drop_column("leads", "buy_on")
