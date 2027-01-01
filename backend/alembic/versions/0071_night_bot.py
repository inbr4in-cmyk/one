"""Night bot for Instagram and WhatsApp (owner, 18.12.2026): answers clients out of working hours

Revision ID: 0071
Revises: 0070

Safe on the live database: one new column with a default (external_messages.bot = false for every old message),
one new empty table bot_sessions and two rows in role_permissions (bot.view/edit for the owner role only).
No existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("external_messages", sa.Column("bot", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.create_table(
        "bot_sessions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("conversation_id", sa.BigInteger(), sa.ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("lead_id", sa.BigInteger(), sa.ForeignKey("leads.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replies", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("data", JSONB(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("last_in_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for action in ("view", "edit"):
        op.execute(f"""
            INSERT INTO role_permissions (role_id, module, action, scope)
            SELECT r.id, 'bot', '{action}', 'network' FROM roles r WHERE r.code = 'owner'
            ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'bot'")
    op.drop_table("bot_sessions")
    op.drop_column("external_messages", "bot")
