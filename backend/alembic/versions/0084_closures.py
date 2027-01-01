"""«Школа не работает» (owner's ТЗ 01.01.2027): days off, holidays and vacations in the schedule; the lessons they cancel;
the right schedule.closures.

Revision ID: 0084
Revises: 0083
"""

import sqlalchemy as sa

from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "school_closures",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("date_from", sa.Date, nullable=False),
        sa.Column("date_to", sa.Date, nullable=False),
        sa.Column("branch_id", sa.Integer, sa.ForeignKey("branches.id"), nullable=True),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("lessons", sa.Integer, nullable=False, server_default="0"),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_school_closures_dates", "school_closures", ["date_from", "date_to"])
    op.add_column("lessons", sa.Column("closure_id", sa.Integer, nullable=True))
    op.create_index("ix_lessons_closure_id", "lessons", ["closure_id"])
    # The owner everything; branch admins their branch; roles named «...менеджер...» with their schedule scope
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'schedule', 'closures', 'network' FROM roles r WHERE r.code = 'owner'
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'schedule', 'closures', 'branch' FROM roles r WHERE r.code IN ('branch_admin', 'office_manager')
        ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'schedule', 'closures', p.scope FROM roles r JOIN role_permissions p ON p.role_id = r.id
        WHERE p.module = 'schedule' AND p.action = 'view' AND lower(r.name) LIKE '%менеджер%' AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'schedule' AND action = 'closures'")
    op.drop_index("ix_lessons_closure_id", "lessons")
    op.drop_column("lessons", "closure_id")
    op.drop_index("ix_school_closures_dates", "school_closures")
    op.drop_table("school_closures")
