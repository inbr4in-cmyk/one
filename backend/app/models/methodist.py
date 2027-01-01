"""Methodist dashboard (owner's ТЗ, 15.12.2026): the parent feedback teachers give once a month and the methodist's own
marks on the lists (called the parents about absences; decision on a score below the threshold)."""
from datetime import date

from sqlalchemy import Date, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DateN, StrN, fk


class ParentFeedback(IdMixin, TimestampMixin, Base):
    """«Обратная связь родителю»: a teacher talked to a student's parent (call, WhatsApp, meeting)."""
    __tablename__ = "parent_feedback"

    student_id: Mapped[int] = fk("students.id")
    teacher_id: Mapped[int] = fk("users.id")
    given_on: Mapped[date] = mapped_column(Date, index=True)
    method: Mapped[str] = mapped_column(String(16))  # call | whatsapp | meeting
    text: Mapped[str] = mapped_column(String(2000))


class MethodistMark(IdMixin, TimestampMixin, Base):
    """kind «absence»: ref = the month YYYY-MM, contacted yes/no; kind «low»: ref = a:<attempt id> | o:<old score id>,
    the methodist's decision, its deadline and status (new | work | closed)."""
    __tablename__ = "methodist_marks"
    __table_args__ = (UniqueConstraint("kind", "student_id", "ref"),)

    kind: Mapped[str] = mapped_column(String(16))
    student_id: Mapped[int] = fk("students.id")
    ref: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="new")
    decision: Mapped[str | None] = mapped_column(String(32), default=None)
    due_on: Mapped[DateN]
    comment: Mapped[str | None] = mapped_column(String(1000), default=None)
    updated_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)
