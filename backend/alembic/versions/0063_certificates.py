"""Certificates after a good Final Test; names in Latin letters; level codes (owner's ТЗ, 17.12.2026)

Revision ID: 0063
Revises: 0062

Safe on the live database: a new empty table certificates; new empty columns students.name_en, users.name_en;
levels.cert_code filled from the level names (FF1…FF4, A1, A2, A2+, B1, B2, C1) and editable later. Nothing is removed.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None

CODES = [("family & friends 1", "FF1"), ("family & friends 2", "FF2"), ("family & friends 3", "FF3"), ("family & friends 4", "FF4"),
         ("beginner", "A1"), ("elementary", "A2"), ("pre-intermediate", "A2+"), ("intermediate", "B1"),
         ("upper-intermediate", "B2"), ("advanced", "C1")]


def upgrade() -> None:
    op.add_column("students", sa.Column("name_en", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("name_en", sa.String(255), nullable=True))
    op.add_column("levels", sa.Column("cert_code", sa.String(8), nullable=True))
    for name, code in CODES:
        op.execute(sa.text("UPDATE levels SET cert_code = :c WHERE lower(trim(name)) = :n AND cert_code IS NULL").bindparams(c=code, n=name))
    op.create_table(
        "certificates",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id"), nullable=False, index=True),
        sa.Column("level_id", sa.BigInteger, sa.ForeignKey("levels.id"), nullable=False),
        sa.Column("attempt_id", sa.BigInteger, sa.ForeignKey("attempts.id"), nullable=False),
        sa.Column("group_id", sa.BigInteger, sa.ForeignKey("groups.id"), nullable=True),
        sa.Column("branch_id", sa.BigInteger, sa.ForeignKey("branches.id"), nullable=True),
        sa.Column("token", sa.String(32), nullable=False, unique=True),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(255), nullable=True),
        sa.Column("revoked_by", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("certificates_student_level_uq", "certificates", ["student_id", "level_id"], unique=True,
                    postgresql_where=sa.text("revoked_at IS NULL"))


def downgrade() -> None:
    op.drop_table("certificates")
    op.drop_column("levels", "cert_code")
    op.drop_column("users", "name_en")
    op.drop_column("students", "name_en")
