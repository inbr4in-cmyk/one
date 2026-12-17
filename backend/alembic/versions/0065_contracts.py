"""Student contracts (owner 17.12.2026): table, rights contracts.view/edit/manage

Revision ID: 0065
Revises: 0064

Safe on the live database: a new empty table contracts; rights contracts.view/edit/manage for the owner role (network),
contracts.view/edit (branch) for branch admins and office managers. Contracts are created later by the job
`contracts-fix` (preview first) and for new students automatically. Nothing is removed.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contracts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id"), nullable=False),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id"), nullable=False, index=True),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("seq", sa.Integer, nullable=True),
        sa.Column("contract_date", sa.Date, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="waiting"),
        sa.Column("customer", JSONB, nullable=False, server_default="{}"),
        sa.Column("book_kind", sa.String(255), nullable=True),
        sa.Column("photo_ok", sa.Boolean, nullable=True),
        sa.Column("data", JSONB, nullable=False, server_default="{}"),
        sa.Column("missing", JSONB, nullable=False, server_default="[]"),
        sa.Column("template_version", sa.Integer, nullable=True),
        sa.Column("pdf_hash", sa.String(255), nullable=True),
        sa.Column("scan_path", sa.String(255), nullable=True),
        sa.Column("scan_name", sa.String(255), nullable=True),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signed_by", sa.Integer, nullable=True),
        sa.Column("terminated_on", sa.Date, nullable=True),
        sa.Column("terminate_reason", sa.String(255), nullable=True),
        sa.Column("created_by", sa.Integer, nullable=True),
        sa.Column("date_source", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("year", "number", name="contracts_year_number_key"),
        sa.UniqueConstraint("student_id", name="contracts_student_key"),
    )
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'contracts', a.action, 'network' FROM roles r CROSS JOIN (VALUES ('view'), ('edit'), ('manage')) AS a(action)
        WHERE r.code = 'owner' ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'contracts', a.action, 'branch' FROM roles r CROSS JOIN (VALUES ('view'), ('edit')) AS a(action)
        WHERE r.code IN ('branch_admin', 'office_manager') AND r.archived_at IS NULL
        ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'contracts'")
    op.drop_table("contracts")
