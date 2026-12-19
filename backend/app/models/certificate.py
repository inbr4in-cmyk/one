"""Certificates of level completion after a good Final Test (owner's ТЗ, 17.12.2026). Everything printed on the
certificate is copied into `data` when it is issued, so a later change of teacher, group or level does not change it."""
from datetime import datetime

from sqlalchemy import DateTime, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DTN, IntN, StrN, fk


class Certificate(IdMixin, TimestampMixin, Base):
    __tablename__ = "certificates"
    __table_args__ = (
        Index("certificates_student_level_uq", "student_id", "level_id", unique=True, postgresql_where=text("revoked_at IS NULL")),
    )

    student_id: Mapped[int] = fk("students.id")
    level_id: Mapped[int] = fk("levels.id")
    attempt_id: Mapped[int | None] = fk("attempts.id", nullable=True)
    old_score_id: Mapped[int | None] = fk("old_test_scores.id", nullable=True)  # a Final Test typed in by hand (owner, 18.12.2026)
    group_id: Mapped[int | None] = fk("groups.id", nullable=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    # the QR on the certificate opens /cert/<token>: is it real (name, level, dates; no scores)
    token: Mapped[str] = mapped_column(String(32), unique=True)
    data: Mapped[dict] = mapped_column(JSONB)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[DTN]
    revoke_reason: Mapped[StrN]
    revoked_by: Mapped[IntN]
