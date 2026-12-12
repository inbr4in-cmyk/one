"""Word lists for homework (owner, 11.12.2026): the textbook's vocabulary by level and topic, a check taken once."""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import IntN, StrN, fk


class VocabTopic(IdMixin, TimestampMixin, Base):
    """One topic of a level. The words are loaded on the server from the school's files, never kept in the repository."""
    __tablename__ = "vocab_topics"
    __table_args__ = (UniqueConstraint("level", "num"),)

    level: Mapped[str] = mapped_column(String(40), index=True)
    num: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(160))
    title_ru: Mapped[StrN]
    title_kk: Mapped[StrN]
    page: Mapped[StrN]
    # [{"en": "Monday", "ipa": "/ˈmʌndeɪ/", "ru": "понедельник", "kk": "дүйсенбі", "ex": null}]
    words: Mapped[list] = mapped_column(JSONB, default=list)


class HomeworkVocab(IdMixin, Base):
    __tablename__ = "homework_vocab"
    __table_args__ = (UniqueConstraint("homework_id", "topic_id"),)

    homework_id: Mapped[int] = fk("homework.id")
    topic_id: Mapped[int] = fk("vocab_topics.id")


class VocabAttempt(IdMixin, TimestampMixin, Base):
    """The one check of a topic inside a homework: the questions are drawn for this student and kept with their keys."""
    __tablename__ = "vocab_attempts"
    __table_args__ = (UniqueConstraint("homework_id", "topic_id", "student_id"),)

    homework_id: Mapped[int] = fk("homework.id")
    topic_id: Mapped[int] = fk("vocab_topics.id")
    student_id: Mapped[int] = fk("students.id")
    questions: Mapped[list] = mapped_column(JSONB, default=list)
    answers: Mapped[list | None] = mapped_column(JSONB, default=None)
    total: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[IntN]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
