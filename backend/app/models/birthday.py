"""Birthday greetings (owner's ТЗ 26.12.2026): one case per person and year."""
from sqlalchemy import Boolean, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DateN, IntN, fk


class BirthdayCase(IdMixin, TimestampMixin, Base):
    __tablename__ = "birthday_cases"
    __table_args__ = (UniqueConstraint("kind", "ref_id", "year"),)

    kind: Mapped[str] = mapped_column(String(8))  # student | lead
    ref_id: Mapped[int] = mapped_column()
    year: Mapped[int] = mapped_column()
    day: Mapped[DateN]  # the birthday this year
    group: Mapped[str] = mapped_column(String(8))  # current | former | lead
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    name: Mapped[str] = mapped_column(String(255))
    late: Mapped[bool] = mapped_column(Boolean, default=False)  # a Sunday birthday greeted on Monday
    task_id: Mapped[IntN]
    assignee_id: Mapped[IntN]
    # [{key, who: student|parent|lead, name, phone, kind: student|parent|gift_adult|gift_parent, lang, texts: {ru, kk},
    #   sent_at, by, fail}]
    recipients: Mapped[list] = mapped_column(JSONB, default=list)
    chats: Mapped[list] = mapped_column(JSONB, default=list)  # [{user_id, who, status: sent|error|skipped, why, at}]
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | done | skipped
    skip_reason: Mapped[str | None] = mapped_column(String(255), default=None)
    discount_until: Mapped[DateN]
    reminded: Mapped[int] = mapped_column(default=0)  # 1: the 12:00 reminder went, 2: the 18:00 notice to the director
