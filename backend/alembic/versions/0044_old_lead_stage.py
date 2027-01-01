"""CRM column «Старый лид» after «Отказ» in the sales funnel (owner, 08.12.2026)

Revision ID: 0044
Revises: 0043

Safe on the live database: one new row in lead_stages, put after the last column. No lead is moved.
"""
import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    db = op.get_bind()
    pid = db.execute(sa.text("SELECT id FROM pipelines WHERE code = 'main'")).scalar()
    if pid is None or db.execute(sa.text("SELECT 1 FROM lead_stages WHERE pipeline_id = :p AND code = 'old'"), {"p": pid}).scalar():
        return
    last = db.execute(sa.text('SELECT COALESCE(MAX("order"), 0) FROM lead_stages WHERE pipeline_id = :p'), {"p": pid}).scalar()
    db.execute(sa.text(
        'INSERT INTO lead_stages (pipeline_id, name, code, "order", color, is_won, is_lost, created_at, updated_at) '
        "VALUES (:p, 'Старый лид', 'old', :o, '#8A93A6', false, false, now(), now())"), {"p": pid, "o": last + 1})


def downgrade() -> None:
    op.get_bind().execute(sa.text(
        "DELETE FROM lead_stages s WHERE s.code = 'old' AND NOT EXISTS (SELECT 1 FROM leads l WHERE l.stage_id = s.id)"))
