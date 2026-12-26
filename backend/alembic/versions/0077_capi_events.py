"""Meta Conversions API (owner, 24.12.2026): the events the programme sends to Meta, one row each, sent once.

Revision ID: 0077
Revises: 0076

Safe on the live database: one new empty table. No existing row changes.
"""
import sqlalchemy as sa
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capi_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("ref_id", sa.Integer, nullable=False),
        sa.Column("lead_id", sa.BigInteger, sa.ForeignKey("leads.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("event_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("kind", "ref_id"),
    )
    op.create_index("capi_events_status_ix", "capi_events", ["status"])


def downgrade() -> None:
    op.drop_table("capi_events")
