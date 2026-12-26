"""English word games of the student cabinet and the live class quiz (owner, 28.11.2026)."""

from sqlalchemy import Boolean, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import DT, DTN, Int, IntN, Json, fk


class GameRound(IdMixin, Base):
    """One round of a word game. The words are kept here: the answers are checked on the server."""

    __tablename__ = "game_rounds"

    student_id: Mapped[int] = fk("students.id")
    game: Mapped[str] = mapped_column(String(16))  # scramble | pairs | search | daily
    started_at: Mapped[DT]
    finished_at: Mapped[DTN]
    payload: Mapped[Json]
    correct: Mapped[Int]
    total: Mapped[Int]
    won: Mapped[bool] = mapped_column(Boolean, default=False)
    coins: Mapped[Int]


class Quiz(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "quizzes"

    title: Mapped[str] = mapped_column(String(160))
    topic: Mapped[str | None] = mapped_column(String(80), default=None)
    owner_id: Mapped[int] = fk("users.id")
    # copied from a ready set: its code, so the list can say where it came from
    source: Mapped[str | None] = mapped_column(String(40), default=None)


class QuizQuestion(IdMixin, Base):
    __tablename__ = "quiz_questions"

    quiz_id: Mapped[int] = fk("quizzes.id", ondelete="CASCADE")
    pos: Mapped[Int]
    text: Mapped[str] = mapped_column(String(300))
    options: Mapped[Json]  # 2..4 strings
    correct: Mapped[Int]  # index in options
    seconds: Mapped[int] = mapped_column(default=20)


class QuizGame(IdMixin, Base):
    """A live game. The questions are copied in at the start, so editing the quiz later does not touch a played game."""

    __tablename__ = "quiz_games"

    quiz_id: Mapped[int | None] = fk("quizzes.id", nullable=True, ondelete="SET NULL")
    title: Mapped[str] = mapped_column(String(160))
    host_id: Mapped[int] = fk("users.id")
    group_id: Mapped[int | None] = fk("groups.id", nullable=True)
    code: Mapped[str] = mapped_column(String(8), index=True)
    status: Mapped[str] = mapped_column(String(12), default="lobby")  # lobby | question | reveal | finished
    questions: Mapped[Json]
    q_index: Mapped[int] = mapped_column(default=-1)
    q_started_at: Mapped[DTN]
    created_at: Mapped[DT]
    finished_at: Mapped[DTN]


class QuizPlayer(IdMixin, Base):
    __tablename__ = "quiz_players"
    __table_args__ = (UniqueConstraint("game_id", "student_id"),)

    game_id: Mapped[int] = fk("quiz_games.id", ondelete="CASCADE")
    student_id: Mapped[int] = fk("students.id")
    name: Mapped[str] = mapped_column(String(80))
    score: Mapped[Int]
    right: Mapped[Int]
    joined_at: Mapped[DT]


class QuizAnswer(IdMixin, Base):
    __tablename__ = "quiz_answers"
    __table_args__ = (UniqueConstraint("player_id", "q_index"),)

    game_id: Mapped[int] = fk("quiz_games.id", ondelete="CASCADE")
    player_id: Mapped[int] = fk("quiz_players.id", ondelete="CASCADE")
    q_index: Mapped[int] = mapped_column()
    choice: Mapped[IntN]
    correct: Mapped[bool] = mapped_column(Boolean, default=False)
    points: Mapped[Int]
    ms: Mapped[Int]
