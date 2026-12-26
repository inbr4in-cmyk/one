"""Face ID reports in the timesheet: who came when (owner, 09.12.2026)

Revision ID: 0045
Revises: 0044

Safe on the live database: two new empty tables, one empty column in lessons, one flag in rooms.
"""
import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "face_people",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("branch_id", "device_id"),
    )
    op.create_table(
        "face_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("person_id", sa.BigInteger, sa.ForeignKey("face_people.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("day", sa.Date, nullable=False, index=True),
        sa.UniqueConstraint("person_id", "at"),
    )
    op.add_column("lessons", sa.Column("teacher_late_min", sa.Integer, nullable=True))
    # rooms away from the branch's door: Face ID does not check lessons there. Rooms with their own teacher pay
    # («Шу») and online rooms start with the mark; the administrator changes it in Справочники → Кабинеты.
    op.add_column("rooms", sa.Column("off_site", sa.Boolean, nullable=False, server_default="false"))
    op.execute("UPDATE rooms SET off_site = true WHERE teacher_rate IS NOT NULL OR name ILIKE '%online%' OR name ILIKE '%онлайн%'")


def downgrade() -> None:
    op.drop_column("rooms", "off_site")
    op.drop_column("lessons", "teacher_late_min")
    op.drop_table("face_events")
    op.drop_table("face_people")
