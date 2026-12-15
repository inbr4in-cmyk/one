"""Sales plan by week and branch (owner's ТЗ, 08.12.2026): the director sets it, the programme counts the fact."""
from datetime import date

from sqlalchemy import Date, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DTN, IntN, StrN, TextN, fk

METRICS = ("leads", "trial_booked", "trial_visited", "sales")


class SalesPlan(IdMixin, TimestampMixin, Base):
    """One week of one branch, set by hand or loaded from a file. No row: the week lives by the norm."""
    __tablename__ = "sales_plan"
    __table_args__ = (UniqueConstraint("branch_id", "week_start"),)

    branch_id: Mapped[int] = fk("branches.id")
    week_start: Mapped[date] = mapped_column(Date, index=True)  # Monday
    week_end: Mapped[date] = mapped_column(Date)  # Sunday
    leads_plan: Mapped[int] = mapped_column(Integer, default=0)
    trial_booked_plan: Mapped[int] = mapped_column(Integer, default=0)
    trial_visited_plan: Mapped[int] = mapped_column(Integer, default=0)
    sales_plan: Mapped[int] = mapped_column(Integer, default=0)
    students_target: Mapped[IntN]
    source: Mapped[str] = mapped_column(String(8), default="manual")  # manual | import
    comment: Mapped[StrN]
    updated_by: Mapped[IntN]


class SalesPlanNorm(IdMixin, TimestampMixin, Base):
    """The weekly norm of a branch from a Monday on; a newer one does not change the weeks before it."""
    __tablename__ = "sales_plan_norm"
    __table_args__ = (UniqueConstraint("branch_id", "valid_from"),)

    branch_id: Mapped[int] = fk("branches.id")
    valid_from: Mapped[date] = mapped_column(Date)
    leads: Mapped[int] = mapped_column(Integer, default=0)
    trial_booked: Mapped[int] = mapped_column(Integer, default=0)
    trial_visited: Mapped[int] = mapped_column(Integer, default=0)
    sales: Mapped[int] = mapped_column(Integer, default=0)
    sales_manager_id: Mapped[int | None] = fk("users.id", nullable=True)
    office_manager_id: Mapped[int | None] = fk("users.id", nullable=True)
    updated_by: Mapped[IntN]


class PlanStudents(IdMixin, TimestampMixin, Base):
    """How many active students the branch had at the end of a week: written every night for the running week,
    so a past week keeps its number."""
    __tablename__ = "sales_plan_students"
    __table_args__ = (UniqueConstraint("branch_id", "week_start"),)

    branch_id: Mapped[int] = fk("branches.id")
    week_start: Mapped[date] = mapped_column(Date)
    students: Mapped[int] = mapped_column(Integer)


class ContentPlanItem(IdMixin, TimestampMixin, Base):
    """One line of the SMM content plan (owner, 15.12.2026): the SMM loads the week from Excel, the fact is marked here."""
    __tablename__ = "content_plan_items"

    week_start: Mapped[date] = mapped_column(Date, index=True)  # Monday
    day: Mapped[date] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer, default=0)
    time_text: Mapped[StrN] = mapped_column(String(32), nullable=True)  # «17:40» or «весь день»
    account: Mapped[StrN] = mapped_column(String(120), nullable=True)
    format: Mapped[str] = mapped_column(String(64))
    qty: Mapped[int] = mapped_column(Integer, default=1)
    code: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str] = mapped_column(Text)
    coauthor: Mapped[StrN] = mapped_column(String(255), nullable=True)
    rubric: Mapped[StrN] = mapped_column(String(120), nullable=True)
    lang: Mapped[StrN] = mapped_column(String(16), nullable=True)
    code_word: Mapped[StrN] = mapped_column(String(120), nullable=True)
    script: Mapped[TextN] = mapped_column(Text, nullable=True)
    responsible: Mapped[StrN] = mapped_column(String(120), nullable=True)
    # the fact: planned | ready | published | missed
    status: Mapped[str] = mapped_column(String(16), default="planned")
    done_qty: Mapped[IntN]
    link: Mapped[StrN] = mapped_column(String(500), nullable=True)
    note: Mapped[StrN] = mapped_column(String(500), nullable=True)
    marked_by: Mapped[IntN]
    marked_at: Mapped[DTN]
    uploaded_by: Mapped[IntN]
