from sqlalchemy import Integer, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import Int, Money, StrN, fk


class Branch(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "branches"

    name: Mapped[str] = mapped_column(String(120))
    address: Mapped[StrN]
    phone: Mapped[StrN]
    hours: Mapped[StrN]
    # the branch's card in 2GIS: its reviews are loaded by the button (owner, 10.12.2026)
    gis_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Kaspi Pay link of the branch: the «Оплатить через Kaspi» button of the app and the cabinet opens it
    pay_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    floor: Mapped[str | None] = mapped_column(String(16), nullable=True)  # «этаж» in the справка address
    admin_id: Mapped[int | None] = fk("users.id", nullable=True, use_alter=True)


class Room(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "rooms"

    branch_id: Mapped[int] = fk("branches.id")
    name: Mapped[str] = mapped_column(String(64))
    capacity: Mapped[Int]
    equipment: Mapped[StrN]
    # active | repair
    status: Mapped[str] = mapped_column(String(16), default="active")
    # Fixed teacher pay for any group/duo/individual lesson held here (no per-student extra). Such a room
    # cannot be deleted.
    teacher_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # lessons here are held away from the branch's door (another address, online): Face ID does not check them
    off_site: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Level(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "levels"

    name: Mapped[str] = mapped_column(String(80))
    code: Mapped[str] = mapped_column(String(32), unique=True)
    color: Mapped[str] = mapped_column(String(16), default="#1A6FD1")
    lesson_price: Mapped[Money]
    order: Mapped[Int]
    track: Mapped[str] = mapped_column(String(16), default="adults")  # adults | kids | exam
    duration_months: Mapped[Int]
    next_level_id: Mapped[int | None] = fk("levels.id", nullable=True)
    cert_code: Mapped[str | None] = mapped_column(String(8), nullable=True, default=None)  # A2, B1, FF3 … on the certificate
    is_kids: Mapped[bool] = mapped_column(Boolean, default=False)
    # Teacher pay per held lesson of this course in any format (group, duo, individual); None = the usual rates.
    teacher_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PlanItem(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """One lesson of a level's plan («Справочники» → уровень → «План»). Removed items are archived: held lessons
    keep pointing at what was taught."""
    __tablename__ = "level_plan_items"

    level_id: Mapped[int] = fk("levels.id", index=True)
    position: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(500))
    # lesson | progress_test | final_test
    kind: Mapped[str] = mapped_column(String(16), default="lesson")
