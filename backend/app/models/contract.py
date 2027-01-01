"""Student contract (owner's ТЗ 15.12.2026, owner 17.12.2026: every student, old ones too, gets one automatically).

Number: the school's counter of the year. 2026 continues the numbers typed in the cards (…121, 122, …); from 2027 the
counter starts again from 1 each year. The text is in `number` and in students.contract_no. The PDF is made from the
owner's Word template whenever it is opened; after signing, the values are frozen in `data` and the PDF keeps its hash."""

from sqlalchemy import Boolean, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DTN, DateN, IntN, StrN, fk


class Contract(IdMixin, TimestampMixin, Base):
    __tablename__ = "contracts"
    __table_args__ = (UniqueConstraint("year", "number", name="contracts_year_number_key"),
                      UniqueConstraint("student_id", name="contracts_student_key"))

    student_id: Mapped[int] = fk("students.id")
    branch_id: Mapped[int] = fk("branches.id")
    number: Mapped[str] = mapped_column(String(32))
    year: Mapped[int] = mapped_column(Integer)
    seq: Mapped[IntN]  # empty for a number typed by hand that is not a plain counter value
    contract_date: Mapped[DateN]
    # waiting (Ждёт данных) | ready (Готов) | signed (Подписан) | terminated (Расторгнут)
    status: Mapped[str] = mapped_column(String(16), default="waiting")
    # the customer's own data typed by the manager: name, phone, relation, document, address; iin sealed, iin_tail
    customer: Mapped[dict] = mapped_column(JSONB, default=dict)
    book_kind: Mapped[StrN]  # paid | free | none; empty = taken from the payments
    photo_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)  # frozen values of a signed contract
    missing: Mapped[list] = mapped_column(JSONB, default=list)
    template_version: Mapped[IntN]
    pdf_hash: Mapped[StrN]
    scan_path: Mapped[StrN]
    scan_name: Mapped[StrN]
    signed_at: Mapped[DTN]
    signed_by: Mapped[IntN]
    terminated_on: Mapped[DateN]
    terminate_reason: Mapped[StrN]
    created_by: Mapped[IntN]
    date_source: Mapped[StrN]  # card | study_start | first_group | registered
