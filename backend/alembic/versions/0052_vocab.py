"""Word lists for homework (owner, 11.12.2026)

Revision ID: 0052
Revises: 0051

Safe on the live database: three new empty tables; nothing existing is touched.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "vocab_topics", sa.Column("id", sa.BigInteger, primary_key=True), *_ts(),
        sa.Column("level", sa.String(40), nullable=False, index=True), sa.Column("num", sa.Integer, nullable=False),
        sa.Column("title", sa.String(160), nullable=False), sa.Column("title_ru", sa.String(255)), sa.Column("title_kk", sa.String(255)),
        sa.Column("page", sa.String(255)), sa.Column("words", JSONB, nullable=False, server_default="[]"),
        sa.UniqueConstraint("level", "num"))
    op.create_table(
        "homework_vocab", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("homework_id", sa.BigInteger, sa.ForeignKey("homework.id"), nullable=False, index=True),
        sa.Column("topic_id", sa.BigInteger, sa.ForeignKey("vocab_topics.id"), nullable=False, index=True),
        sa.UniqueConstraint("homework_id", "topic_id"))
    op.create_table(
        "vocab_attempts", sa.Column("id", sa.BigInteger, primary_key=True), *_ts(),
        sa.Column("homework_id", sa.BigInteger, sa.ForeignKey("homework.id"), nullable=False, index=True),
        sa.Column("topic_id", sa.BigInteger, sa.ForeignKey("vocab_topics.id"), nullable=False, index=True),
        sa.Column("student_id", sa.BigInteger, sa.ForeignKey("students.id"), nullable=False, index=True),
        sa.Column("questions", JSONB, nullable=False, server_default="[]"), sa.Column("answers", JSONB),
        sa.Column("total", sa.Integer, nullable=False, server_default="0"), sa.Column("score", sa.Integer),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("homework_id", "topic_id", "student_id"))


def downgrade() -> None:
    op.drop_table("vocab_attempts")
    op.drop_table("homework_vocab")
    op.drop_table("vocab_topics")
