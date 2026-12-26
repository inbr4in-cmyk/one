"""Word games of the student cabinet and the live class quiz (owner, 28.11.2026)

Revision ID: 0031
Revises: 0030

Safe on the live database: six new empty tables.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

ID = lambda: sa.Column("id", sa.BigInteger, primary_key=True)  # noqa: E731
TS = lambda name, null=False: sa.Column(name, sa.DateTime(timezone=True), nullable=null)  # noqa: E731


def ref(name, target, null=False, ondelete="RESTRICT"):
    return sa.Column(name, sa.BigInteger, sa.ForeignKey(target, ondelete=ondelete), nullable=null)


def upgrade() -> None:
    op.create_table(
        "game_rounds", ID(), ref("student_id", "students.id"), sa.Column("game", sa.String(16), nullable=False),
        TS("started_at"), TS("finished_at", True), sa.Column("payload", JSONB, nullable=False, server_default="{}"),
        sa.Column("correct", sa.Integer, nullable=False, server_default="0"), sa.Column("total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("won", sa.Boolean, nullable=False, server_default=sa.false()), sa.Column("coins", sa.Integer, nullable=False, server_default="0"))
    op.create_index("ix_game_rounds_student_id", "game_rounds", ["student_id"])
    op.create_table(
        "quizzes", ID(), sa.Column("title", sa.String(160), nullable=False), sa.Column("topic", sa.String(80), nullable=True),
        ref("owner_id", "users.id"), sa.Column("source", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()), TS("archived_at", True))
    op.create_index("ix_quizzes_owner_id", "quizzes", ["owner_id"])
    op.create_table(
        "quiz_questions", ID(), ref("quiz_id", "quizzes.id", ondelete="CASCADE"), sa.Column("pos", sa.Integer, nullable=False, server_default="0"),
        sa.Column("text", sa.String(300), nullable=False), sa.Column("options", JSONB, nullable=False, server_default="[]"),
        sa.Column("correct", sa.Integer, nullable=False, server_default="0"), sa.Column("seconds", sa.Integer, nullable=False, server_default="20"))
    op.create_index("ix_quiz_questions_quiz_id", "quiz_questions", ["quiz_id"])
    op.create_table(
        "quiz_games", ID(), ref("quiz_id", "quizzes.id", True, "SET NULL"), sa.Column("title", sa.String(160), nullable=False),
        ref("host_id", "users.id"), ref("group_id", "groups.id", True), sa.Column("code", sa.String(8), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="lobby"), sa.Column("questions", JSONB, nullable=False, server_default="[]"),
        sa.Column("q_index", sa.Integer, nullable=False, server_default="-1"), TS("q_started_at", True), TS("created_at"), TS("finished_at", True))
    for col in ("quiz_id", "host_id", "group_id", "code"):
        op.create_index(f"ix_quiz_games_{col}", "quiz_games", [col])
    op.create_table(
        "quiz_players", ID(), ref("game_id", "quiz_games.id", ondelete="CASCADE"), ref("student_id", "students.id"),
        sa.Column("name", sa.String(80), nullable=False), sa.Column("score", sa.Integer, nullable=False, server_default="0"),
        sa.Column("right", sa.Integer, nullable=False, server_default="0"), TS("joined_at"),
        sa.UniqueConstraint("game_id", "student_id"))
    op.create_index("ix_quiz_players_game_id", "quiz_players", ["game_id"])
    op.create_index("ix_quiz_players_student_id", "quiz_players", ["student_id"])
    op.create_table(
        "quiz_answers", ID(), ref("game_id", "quiz_games.id", ondelete="CASCADE"), ref("player_id", "quiz_players.id", ondelete="CASCADE"),
        sa.Column("q_index", sa.Integer, nullable=False), sa.Column("choice", sa.Integer, nullable=True),
        sa.Column("correct", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("points", sa.Integer, nullable=False, server_default="0"), sa.Column("ms", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("player_id", "q_index"))
    op.create_index("ix_quiz_answers_game_id", "quiz_answers", ["game_id"])
    op.create_index("ix_quiz_answers_player_id", "quiz_answers", ["player_id"])


def downgrade() -> None:
    for t in ("quiz_answers", "quiz_players", "quiz_games", "quiz_questions", "quizzes", "game_rounds"):
        op.drop_table(t)
