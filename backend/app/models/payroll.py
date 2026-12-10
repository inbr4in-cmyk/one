from sqlalchemy import BigInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models._types import DateN, DT, DTN, D, IntN, Money, StrN, fk


class RateSetting(IdMixin, TimestampMixin, Base):
    """Rates change from a date; past calculations keep the old value (ТЗ 10.1)."""

    __tablename__ = "rate_settings"
    __table_args__ = (UniqueConstraint("key", "effective_from"),)

    key: Mapped[str] = mapped_column(String(48))
    value: Mapped[Money]
    effective_from: Mapped[D]
    created_by: Mapped[IntN]


class Accrual(IdMixin, TimestampMixin, Base):
    __tablename__ = "accruals"
    # One fact can never produce the same bonus twice (ТЗ 10.5).
    __table_args__ = (UniqueConstraint("user_id", "kind", "ref_type", "ref_id"),)

    user_id: Mapped[int] = fk("users.id")
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    # lesson | trial_retention | final_test | trial_visit | return | sale | salary | bonus | deduction | reversal
    kind: Mapped[str] = mapped_column(String(24))
    amount: Mapped[Money]  # negative for deductions/reversals
    ref_type: Mapped[StrN]
    ref_id: Mapped[IntN]
    description: Mapped[str] = mapped_column(String(255))
    created_by: Mapped[IntN]
    day: Mapped[DateN]  # the school day of the fact (the trial lesson, the payment): for the «3 в день» norm
    # a lesson's pay set by an administrator by hand: the automatic count no longer touches it (owner, 30.11.2026)
    fixed_by: Mapped[IntN]
    fixed_at: Mapped[DTN]
    fixed_reason: Mapped[StrN]


class PayrollPeriod(IdMixin, TimestampMixin, Base):
    __tablename__ = "payroll_periods"
    __table_args__ = (UniqueConstraint("period", "branch_id"),)

    period: Mapped[str] = mapped_column(String(7))
    branch_id: Mapped[int] = fk("branches.id")
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | approved | paid
    approved_by: Mapped[IntN]
    approved_at: Mapped[DTN]


class StaffDay(IdMixin, TimestampMixin, Base):
    """Табель: a staff member's day, marked by the branch admin. Salaried staff are paid for the days worked."""

    __tablename__ = "staff_days"
    __table_args__ = (UniqueConstraint("user_id", "day"),)

    user_id: Mapped[int] = fk("users.id")
    branch_id: Mapped[int] = fk("branches.id")
    day: Mapped[D]
    # work | off | sick | vacation | absent
    status: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[IntN]


class FacePerson(IdMixin, TimestampMixin, Base):
    """A person of a branch's Face ID device (owner, 09.12.2026). The device's names are typed in by hand, so each
    one is tied to a staff member once; later reports find the person by the device's id."""

    __tablename__ = "face_people"
    __table_args__ = (UniqueConstraint("branch_id", "device_id"),)

    branch_id: Mapped[int] = fk("branches.id")
    device_id: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(120))
    user_id: Mapped[int | None] = fk("users.id", nullable=True)


class FaceEvent(IdMixin, Base):
    """One pass through the door, as the device's report gives it. Loading the same report twice adds nothing."""

    __tablename__ = "face_events"
    __table_args__ = (UniqueConstraint("person_id", "at"),)

    person_id: Mapped[int] = fk("face_people.id")
    branch_id: Mapped[int] = fk("branches.id")
    at: Mapped[DT]
    day: Mapped[D]  # the school's day of the pass


class StaffPayout(IdMixin, TimestampMixin, Base):
    """«Рассчитаться»: money actually handed to a staff member, one row per part of the pay. Rows of one payment
    share batch_id. A fine withheld at the payment is a negative row (part «deduction»)."""

    __tablename__ = "staff_payouts"

    user_id: Mapped[int] = fk("users.id")
    branch_id: Mapped[int] = fk("branches.id", index=False)
    period: Mapped[str] = mapped_column(String(7), index=True)
    batch_id: Mapped[int | None] = mapped_column(BigInteger, default=None, index=True)
    # salary | rate | kpi | bonus | deduction | carry (what is left from earlier months, or the debt)
    part: Mapped[str] = mapped_column(String(12))
    amount: Mapped[Money]
    paid_on: Mapped[D]
    note: Mapped[StrN]
    expense_id: Mapped[int | None] = fk("expenses.id", nullable=True, index=False)
    created_by: Mapped[IntN]
    cancelled_at: Mapped[DTN]
