"""«Справка об обучении» (owner's ТЗ, 15–17.12.2026). The printed values are copied into `data` when the number is
given, so a later change of group or name does not change an issued справка. Number С-YYYY-NNNN, one row of the
year each; a request from the cabinet with missing data waits for the manager without a number."""

from sqlalchemy import Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DTN, IntN, StrN, fk


class StudyReference(IdMixin, TimestampMixin, Base):
    __tablename__ = "study_references"
    __table_args__ = (UniqueConstraint("year", "seq", name="study_references_year_seq_key"),)

    student_id: Mapped[int] = fk("students.id")
    branch_id: Mapped[int] = fk("branches.id")
    number: Mapped[StrN]  # С-2026-0001, empty while the manager checks a cabinet request
    year: Mapped[IntN]
    seq: Mapped[IntN]
    # review (Проверяет менеджер) → sign (Ждёт подписи) → ready (Готова, scan uploaded); void (Аннулирована)
    status: Mapped[str] = mapped_column(String(16), default="sign")
    purpose: Mapped[str] = mapped_column(String(255), default="по месту требования")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    issued_at: Mapped[DTN]
    created_by: Mapped[IntN]
    created_kind: Mapped[str] = mapped_column(String(16), default="staff")  # staff | student | parent
    scan_path: Mapped[StrN]
    scan_name: Mapped[StrN]
    ready_at: Mapped[DTN]
    void_reason: Mapped[StrN]
    voided_at: Mapped[DTN]
    voided_by: Mapped[IntN]
    task_id: Mapped[IntN]
    review_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    issued_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
