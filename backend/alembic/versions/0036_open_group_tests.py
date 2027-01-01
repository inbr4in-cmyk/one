"""Open group tests by link (owner, 03.12.2026)

Revision ID: 0036
Revises: 0035

Safe on the live database: two new nullable columns; the tests that are not over yet get their link.
"""
import secrets

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_sessions", sa.Column("token", sa.String(40), nullable=True))
    op.create_unique_constraint("uq_test_sessions_token", "test_sessions", ["token"])
    op.add_column("attempts", sa.Column("access_key", sa.String(64), nullable=True))
    bind = op.get_bind()
    for (sid,) in bind.execute(sa.text("SELECT id FROM test_sessions WHERE status <> 'finished'")).all():
        bind.execute(sa.text("UPDATE test_sessions SET token = :t WHERE id = :i"), {"t": secrets.token_urlsafe(18), "i": sid})


def downgrade() -> None:
    op.drop_column("attempts", "access_key")
    op.drop_constraint("uq_test_sessions_token", "test_sessions")
    op.drop_column("test_sessions", "token")
