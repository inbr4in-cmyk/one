"""Accruals from facts (ТЗ 10). Every bonus is unique per (user, kind, fact) — see Accrual's constraint."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Accrual, Lesson, Level, PayrollPeriod, Room
from app.services.clock import period_of
from app.services.values import rate


async def period_locked(db: AsyncSession, period: str, branch_id: int | None) -> bool:
    if branch_id is None:
        return False
    p = await db.scalar(select(PayrollPeriod).where(PayrollPeriod.period == period, PayrollPeriod.branch_id == branch_id))
    return p is not None and p.status != "draft"


async def on_rates(db: AsyncSession, user_id: int) -> bool:
    """Staff on «оклад only» get no per-fact accruals (lessons, sales, trials…)."""
    from app.models import User
    return (await db.scalar(select(User.pay_scheme).where(User.id == user_id))) != "salary"


TIMESHEET_FROM = "2026-11"
WORK_WEEKDAYS = (0, 1, 2, 3, 4, 5)  # Mon–Sat; Sunday is a day off


def month_days(period: str) -> list[date]:
    from datetime import timedelta
    y, m = (int(x) for x in period.split("-"))
    d, out = date(y, m, 1), []
    while d.month == m:
        out.append(d)
        d += timedelta(days=1)
    return out


def norm_days(period: str) -> int:
    """Working days in the month (Mon–Sat): the salary is divided by this."""
    return sum(1 for d in month_days(period) if d.weekday() in WORK_WEEKDAYS)


async def worked_days(db: AsyncSession, user_id: int, period: str) -> tuple[int, int]:
    from app.models import StaffDay
    days = month_days(period)
    n = await db.scalar(select(func.count()).select_from(StaffDay).where(
        StaffDay.user_id == user_id, StaffDay.status == "work", StaffDay.day >= days[0], StaffDay.day <= days[-1]))
    return int(n or 0), norm_days(period)


async def accrue_salary(db: AsyncSession, user, period: str) -> int:
    """The month's fixed salary as one accrual per person and month. The amount follows the staff card while the
    month's sheet is not approved; nothing is added for an inactive person or without a salary."""
    from app.models import UserBranch
    ref_id = int(period.replace("-", ""))
    existing = await db.scalar(select(Accrual).where(Accrual.user_id == user.id, Accrual.kind == "salary",
                                                     Accrual.ref_type == "salary", Accrual.ref_id == ref_id))
    if existing is None and not (user.salary and user.pay_scheme in ("salary", "both")):
        return 0
    want = user.salary if user.pay_scheme in ("salary", "both") and user.is_active and user.archived_at is None else 0
    days_note = ""
    if want and period >= TIMESHEET_FROM:
        # From November 2026 the salary is paid for the days marked «work» in the timesheet (табель).
        worked, norm = await worked_days(db, user.id, period)
        want = round(want * worked / norm) if norm else 0
        days_note = f": {worked} из {norm} дн."
    y, m = period.split("-")
    desc = f"Оклад за {m}.{y}{days_note}"
    if existing is not None:
        if (existing.amount != want or existing.description != desc) and not await period_locked(db, existing.period, existing.branch_id):
            existing.amount, existing.description = want, desc
            return 1
        return 0
    if not want:
        return 0
    branch_id = await db.scalar(select(func.min(UserBranch.branch_id)).where(UserBranch.user_id == user.id))
    db.add(Accrual(user_id=user.id, kind="salary", amount=want, ref_type="salary", ref_id=ref_id, period=period,
                   branch_id=branch_id, description=desc))
    return 1


async def accrue_salaries(db: AsyncSession, period: str | None = None) -> int:
    from app.models import User
    from app.models.identity import UserKind
    from app.services.clock import today
    period = period or period_of(today())
    n = 0
    for u in await db.scalars(select(User).where(User.kind == UserKind.STAFF)):
        n += await accrue_salary(db, u, period)
    return n


async def accrue_once(
    db: AsyncSession, *, user_id: int, kind: str, amount: int, ref: tuple[str, int], on: date,
    branch_id: int | None, description: str, created_by: int | None = None,
) -> bool:
    """Insert the accrual unless this fact already produced it. Returns True if a new accrual was created."""
    if not await on_rates(db, user_id):
        return False
    stmt = (
        insert(Accrual)
        .values(user_id=user_id, kind=kind, amount=amount, ref_type=ref[0], ref_id=ref[1], period=period_of(on), day=on,
                branch_id=branch_id, description=description, created_by=created_by)
        .on_conflict_do_nothing(constraint="accruals_user_id_kind_ref_type_ref_id_key")
        .returning(Accrual.id)
    )
    return (await db.execute(stmt)).scalar() is not None


# Owner, 10.12.2026: three a day are the norm that the salary covers. The sales person's bonus for a trial visit and
# the bonus for a sale after a trial are paid only from the fourth of the day (the day of the trial lesson, the day of
# the payment), for each person apart. The first three are written with 0 so that the day's count is kept.
# Owner, 10.12.2026, later the same day: the norm counts from 1 December; the days already past are counted again
# by `recalc_norm`.
DAILY_NORM = 3
NORM_FROM = date(2026, 12, 1)
NORM_KINDS = ("trial_visit", "sale")
NORM_TEXT = "в норме, 3 в день"


async def in_daily_norm(db: AsyncSession, user_id: int, kind: str, on: date, ref: tuple[str, int]) -> bool:
    """True while the person has had fewer than three such facts on the day: no bonus for this one."""
    if on < NORM_FROM or kind not in NORM_KINDS:
        return False
    had = await db.scalar(select(func.count()).select_from(Accrual).where(
        Accrual.user_id == user_id, Accrual.kind == kind, Accrual.day == on,
        ~((Accrual.ref_type == ref[0]) & (Accrual.ref_id == ref[1]))))
    return had < DAILY_NORM


def teacher_lesson_pay(n: int, base: int, extra: int, threshold: int) -> int:
    """ТЗ 10.2: 2500 + 100 × (N − 5), and just 2500 when N ≤ 5."""
    return base + extra * max(0, n - threshold)


TRIAL_UNPAID_FROM = date(2026, 11, 1)  # owner, 30.11.2026: a trial visitor brings the teacher nothing from this day
DUO_RATE = 2000  # owner, 30.11.2026: a duo lesson pays 2000 from 01.11.2026 (it was 2500)
NOSHOW_SHARE = 0.5
NOSHOW_TEXT = "ученик не пришёл, урок списан"


async def accrue_lesson(db: AsyncSession, *, teacher_id: int, lesson_id: int, n: int, on: date, branch_id: int,
                        group_name: str, actor_id: int | None, kind: str = "group") -> None:
    """Upsert the pay for one held lesson. If the attendance is corrected later the amount follows; once the
    period is approved, the difference goes into the next open period as a correction."""
    room_rate = await db.scalar(select(Room.teacher_rate).join(Lesson, Lesson.room_id == Room.id).where(Lesson.id == lesson_id))
    level_rate = await db.scalar(select(Level.teacher_rate).join(Lesson, Lesson.level_id == Level.id).where(Lesson.id == lesson_id))
    at_once = False
    if kind == "support":
        # Support: paid by the length of the lesson, the rate is for 30 minutes (1000 → an hour is 2000).
        les = await db.get(Lesson, lesson_id)
        minutes = max(0, round((les.ends_at - les.starts_at).total_seconds() / 60))
        amount = round(await rate(db, "teacher_support_lesson", on) * minutes / 30)
    elif kind == "club":
        amount = await rate(db, "teacher_club_lesson", on)
    elif level_rate:
        # A course with its own pay (IELTS): the same fixed sum for a group, duo or individual lesson.
        amount = level_rate
    elif room_rate:
        # A room with its own pay: the same fixed sum for a group, duo or individual lesson, no per-student extra.
        amount = room_rate
    elif kind in ("individual", "duo"):
        # Individual and duo lessons: a flat rate per held lesson, no per-student extra.
        amount = await rate(db, f"teacher_{kind}_lesson", on)
    else:
        base = await rate(db, "teacher_lesson_base", on)
        extra = await rate(db, "teacher_extra_per_student", on)
        threshold = await rate(db, "teacher_extra_threshold", on)
        amount = teacher_lesson_pay(n, base, extra, threshold)
        if on >= AT_ONCE_FROM and await second_at_once(db, lesson_id, teacher_id):
            amount, at_once = base, True  # two lessons at the same time: the second pays the rate only
    nobody = noshow = trial_lesson = repeat = False
    if kind in ("individual", "duo"):
        # An individual (or duo) lesson nobody came to — the student asked off or did not show up — is not paid,
        # in a room with its own rate too. A trial visitor counted as someone who came until 01.11.2026; since then
        # a lesson only a trial visitor came to is not paid either.
        from app.models import Attendance
        from app.models.learning import AttendanceStatus
        came = await db.scalar(select(func.count()).select_from(Attendance).where(
            Attendance.lesson_id == lesson_id, Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE)),
            *([Attendance.student_id.is_not(None)] if on >= TRIAL_UNPAID_FROM else [])))
        if not came:
            full, amount, nobody = amount, 0, True
            # Owner's rule from 01.11.2026: an individual lesson the student missed and lost from the balance
            # (no warning, or asked off again that month) still pays the teacher. Since 27.11.2026 it is half of
            # what this very lesson pays when held (2000 → 1000, IELTS 5000 → 2500, a room's 3500 → 1750), for all
            # lessons from 01.11 — before that it was a fixed 1000 whatever the lesson.
            # Owner, 30.11.2026: only a miss without a reason pays, and only the first one in a row. Asked off (even
            # when the lesson is charged) and a second miss running bring the teacher nothing.
            if kind == "individual" and on >= date(2026, 11, 1) and await db.scalar(select(Attendance.id).where(
                    Attendance.lesson_id == lesson_id, Attendance.charged.is_(True),
                    Attendance.status == AttendanceStatus.ABSENT).limit(1)):
                if await _missed_before(db, lesson_id):
                    repeat = True
                else:
                    amount, noshow = round(full * NOSHOW_SHARE), True
    if on >= TRIAL_UNPAID_FROM and await db.scalar(select(Lesson.is_trial).where(Lesson.id == lesson_id)):
        amount, noshow, trial_lesson = 0, False, True  # a trial lesson is not paid to the teacher (owner, 30.11.2026)
    late = await db.scalar(select(Lesson.teacher_late_min).where(Lesson.id == lesson_id))
    if late is not None:
        amount, noshow = 0, False  # Face ID: the teacher came after the start, the lesson pays nothing (owner, 09.12.2026)
    if not await on_rates(db, teacher_id):
        amount = 0  # оклад only: the lesson is recorded, the pay is in the salary
    desc = f"Урок {group_name} {on.strftime('%d.%m')}: " + (f"учитель опоздал на {late} мин (Face ID), без оплаты" if late is not None else NOSHOW_TEXT if noshow else "пробный урок, без оплаты" if trial_lesson else "ученик не пришёл повторно, без оплаты" if repeat else "ученик не пришёл, без оплаты" if nobody else f"{n} уч." + (", второй урок в то же время: без доплаты за учеников" if at_once else ""))
    existing = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_type == "lesson",
                                                     Accrual.ref_id == lesson_id))
    if existing is None:
        await accrue_once(db, user_id=teacher_id, kind="lesson", amount=amount, ref=("lesson", lesson_id), on=on,
                          branch_id=branch_id, description=desc, created_by=actor_id)
        return
    if existing.fixed_at is not None:
        return  # set by an administrator by hand: stays until he gives it back to the automatic count
    if existing.amount == amount and existing.user_id == teacher_id:
        return
    if not await period_locked(db, existing.period, existing.branch_id):
        existing.amount, existing.user_id, existing.description = amount, teacher_id, desc
        return
    # Approved period: compensate in the current period.
    from app.services.clock import today

    db.add(Accrual(user_id=existing.user_id, kind="correction", amount=-existing.amount, ref_type=f"lesson:{lesson_id}",
                   ref_id=None, period=period_of(today()), branch_id=branch_id,
                   description=f"Исправление: {existing.description}", created_by=actor_id))
    db.add(Accrual(user_id=teacher_id, kind="correction", amount=amount, ref_type=f"lesson:{lesson_id}", ref_id=None,
                   period=period_of(today()), branch_id=branch_id, description=f"Исправление: {desc}", created_by=actor_id))
    existing.description = f"{existing.description} (исправлено)"


AT_ONCE_FROM = date(2026, 11, 1)  # owner, 01.12.2026


async def second_at_once(db: AsyncSession, lesson_id: int, teacher_id: int) -> bool:
    """The teacher runs two lessons at the same time (his own and a substitution): is this one the second? The
    substitution is the second one; of two of the same sort, the one made later."""
    from app.models.learning import LessonStatus

    lesson = await db.get(Lesson, lesson_id)
    if lesson is None:
        return False
    who = func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id)
    others = list(await db.scalars(select(Lesson).where(
        Lesson.id != lesson.id, who == teacher_id, Lesson.status != LessonStatus.CANCELLED,
        Lesson.starts_at < lesson.ends_at, Lesson.ends_at > lesson.starts_at)))
    mine = lesson.actual_teacher_id is not None and lesson.actual_teacher_id != lesson.teacher_id
    for o in others:
        theirs = o.actual_teacher_id is not None and o.actual_teacher_id != o.teacher_id
        if (mine and not theirs) or (mine == theirs and lesson.id > o.id):
            return True
    return False


async def recalc_at_once(db: AsyncSession, commit: bool) -> dict:
    """One-off (owner, 01.12.2026): group lessons since 01.11 held by a teacher who had another lesson at the same
    time are counted again — the second of the two pays the rate only. Preview changes nothing."""
    from datetime import time

    from sqlalchemy.orm import aliased

    from app.models import Group
    from app.models.learning import LessonStatus
    from app.services.clock import at_local

    other = aliased(Lesson)
    twin = select(other.id).where(
        other.id != Lesson.id, other.status != LessonStatus.CANCELLED,
        func.coalesce(other.actual_teacher_id, other.teacher_id) == func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id),
        other.starts_at < Lesson.ends_at, other.ends_at > Lesson.starts_at).exists()
    rows = list(await db.scalars(
        select(Accrual).join(Lesson, Lesson.id == Accrual.ref_id).join(Group, Group.id == Lesson.group_id)
        .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Group.kind == "group", Lesson.is_support.is_(False),
               Lesson.starts_at >= at_local(AT_ONCE_FROM, time(0)), twin).order_by(Accrual.id)))
    return await recalc_noshow(db, commit, rows)


async def recalc_level(db: AsyncSession, commit: bool) -> dict:
    """One-off (owner, 02.12.2026): held lessons of ordinary groups since 01.11 that stayed on another level with its
    own teacher rate («indiv ielts», 5000) after the group's level was corrected. Such a lesson gets the group's level
    and is counted again by the usual rule. Preview changes nothing."""
    from datetime import date, time

    from app.models import Group, Level
    from app.models.learning import LessonStatus
    from app.services.clock import at_local

    rows = list(await db.scalars(
        select(Accrual).join(Lesson, Lesson.id == Accrual.ref_id).join(Group, Group.id == Lesson.group_id)
        .join(Level, Level.id == Lesson.level_id)
        .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Group.kind == "group", Group.level_id.is_not(None),
               Lesson.is_support.is_(False), Lesson.status != LessonStatus.CANCELLED, Lesson.attendance_marked_at.is_not(None),
               Lesson.level_id != Group.level_id, Level.teacher_rate.is_not(None),
               Lesson.starts_at >= at_local(date(2026, 11, 1), time(0))).order_by(Accrual.id)))
    # The same lessons after somebody moved them to a level without a rate: the pay still stands at the old level's
    # fixed sum (5000), though neither the lesson's level nor its room has such a rate now.
    from app.models import Room

    rates = [r for r in await db.scalars(select(Level.teacher_rate).where(Level.teacher_rate.is_not(None)).distinct()) if r]
    if rates:
        have = {a.id for a in rows}
        stale = await db.scalars(
            select(Accrual).join(Lesson, Lesson.id == Accrual.ref_id).join(Group, Group.id == Lesson.group_id)
            .outerjoin(Level, Level.id == Lesson.level_id).join(Room, Room.id == Lesson.room_id)
            .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Group.kind == "group", Group.level_id.is_not(None),
                   Lesson.is_support.is_(False), Lesson.status != LessonStatus.CANCELLED, Lesson.attendance_marked_at.is_not(None),
                   Accrual.amount.in_(rates), Accrual.fixed_at.is_(None), Level.teacher_rate.is_(None), Room.teacher_rate.is_(None),
                   Lesson.starts_at >= at_local(date(2026, 11, 1), time(0))).order_by(Accrual.id))
        rows += [a for a in stale if a.id not in have]
    for a in rows:
        lesson = await db.get(Lesson, a.ref_id)
        lesson.level_id = (await db.get(Group, lesson.group_id)).level_id
    await db.flush()
    # a group whose own level carries a rate (a real IELTS group) is counted by that rate again: nothing changes there
    return await recalc_noshow(db, commit, rows)


async def _missed_before(db: AsyncSession, lesson_id: int) -> bool:
    """Was the group's previous held lesson missed without a reason too (nobody came, somebody marked absent)?"""
    from app.models import Attendance
    from app.models.learning import AttendanceStatus, LessonStatus

    lesson = await db.get(Lesson, lesson_id)
    if lesson is None or lesson.group_id is None:
        return False
    prev = await db.scalar(select(Lesson.id).where(
        Lesson.group_id == lesson.group_id, Lesson.starts_at < lesson.starts_at, Lesson.status != LessonStatus.CANCELLED,
        Lesson.attendance_marked_at.is_not(None), Lesson.is_support.is_(False)).order_by(Lesson.starts_at.desc()).limit(1))
    if prev is None:
        return False
    marks = [(a.status, a.student_id) for a in await db.scalars(select(Attendance).where(Attendance.lesson_id == prev))]
    came = any(st in (AttendanceStatus.PRESENT, AttendanceStatus.LATE) and sid for st, sid in marks)
    return not came and any(st == AttendanceStatus.ABSENT for st, _ in marks)


async def recalc_noshow(db: AsyncSession, commit: bool, rows: list | None = None) -> dict:
    """One-off after the rule of 27.11.2026: individual lessons since 01.11 that the student missed and lost were paid
    a fixed 1000; now they pay half of the lesson's own rate. Every such lesson is counted again by the current rule
    (the same code as marking attendance). Preview changes nothing; an approved period gets a correction line."""
    from app.modules.academics.router import accrue_for_lesson

    if rows is None:
        rows = list(await db.scalars(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_type == "lesson",
                                                           Accrual.description.like(f"%{NOSHOW_TEXT}%")).order_by(Accrual.id)))
    out = {"lessons": len(rows), "changed": 0, "before": 0, "after": 0, "by_teacher": {}, "lines": []}
    from app.models import User

    for a in rows:
        lesson = await db.get(Lesson, a.ref_id)
        if lesson is None:
            continue
        old = a.amount
        top = await db.scalar(select(func.max(Accrual.id)))
        await accrue_for_lesson(db, lesson, None)
        await db.flush()
        await db.refresh(a)
        # an approved month is not rewritten: the difference comes as correction lines of the current month
        fixes = await db.scalar(select(func.coalesce(func.sum(Accrual.amount), 0)).where(
            Accrual.kind == "correction", Accrual.ref_type == f"lesson:{lesson.id}", Accrual.id > top))
        new = old + fixes if fixes else a.amount
        out["before"] += old
        out["after"] += new
        if new != old:
            out["changed"] += 1
            name = await db.scalar(select(User.full_name).where(User.id == a.user_id))
            out["by_teacher"][name] = out["by_teacher"].get(name, 0) + new - old
            out["lines"].append(f"{a.description}: {old} -> {new} ({name})")
    out["diff"] = out["after"] - out["before"]
    if commit:
        await db.commit()
    else:
        await db.rollback()
    out["applied"] = commit
    return out


async def recalc_absent(db: AsyncSession, commit: bool) -> dict:
    """One-off (owner, 30.11.2026): individual and duo lessons since 01.11 that nobody came to but that still carry
    a pay counted the old way (a lesson marked before the rule, or a rate put on the course later). Each is counted
    again by the current rule: asked off and not charged → 0, missed and charged → half. Preview changes nothing."""
    from app.models import Attendance, Group
    from app.models.learning import AttendanceStatus
    from app.services.clock import at_local
    from datetime import time

    came = select(Attendance.id).where(Attendance.lesson_id == Lesson.id,
                                       Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE))).exists()
    marked = select(Attendance.id).where(Attendance.lesson_id == Lesson.id).exists()
    rows = list(await db.scalars(
        select(Accrual).join(Lesson, Lesson.id == Accrual.ref_id).join(Group, Group.id == Lesson.group_id)
        .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Accrual.amount > 0, Group.kind.in_(("individual", "duo")),
               Lesson.is_support.is_(False), Lesson.starts_at >= at_local(date(2026, 11, 1), time(0)), marked, ~came)
        .order_by(Accrual.id)))
    return await recalc_noshow(db, commit, rows)


async def recalc_trial_duo(db: AsyncSession, commit: bool) -> dict:
    """One-off (owner, 30.11.2026), lessons since 01.11: a trial visitor no longer adds to the teacher's pay and a duo
    lesson pays 2000. The duo rate is set from 01.11, then every duo lesson and every lesson a trial visitor came to is
    counted again by the current rule. Preview changes nothing (the rate too)."""
    from datetime import time

    from app.models import Attendance, Group, RateSetting
    from app.models.learning import AttendanceStatus
    from app.services.clock import at_local

    key = "teacher_duo_lesson"
    for r in await db.scalars(select(RateSetting).where(RateSetting.key == key, RateSetting.effective_from >= TRIAL_UNPAID_FROM)):
        r.value = DUO_RATE
    await db.flush()
    if await rate(db, key, TRIAL_UNPAID_FROM) != DUO_RATE:
        db.add(RateSetting(key=key, value=DUO_RATE, effective_from=TRIAL_UNPAID_FROM))
        await db.flush()
    trial = select(Attendance.id).where(Attendance.lesson_id == Lesson.id, Attendance.student_id.is_(None),
                                        Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE))).exists()
    rows = list(await db.scalars(
        select(Accrual).join(Lesson, Lesson.id == Accrual.ref_id).outerjoin(Group, Group.id == Lesson.group_id)
        .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Accrual.amount > 0, Lesson.is_support.is_(False),
               Lesson.starts_at >= at_local(TRIAL_UNPAID_FROM, time(0)), (Group.kind == "duo") | trial | Lesson.is_trial.is_(True))
        .order_by(Accrual.id)))
    return await recalc_noshow(db, commit, rows)


async def recalc_norm(db: AsyncSession, commit: bool) -> dict:
    """One-off (owner, 10.12.2026): the «3 в день» norm counts from 01.12.2026, so the bonuses for a trial visit and
    for a sale after a trial that were already written since that day are counted again: for each person and day the
    first three (in the order they were written) become 0, the rest stay. A bonus that a refund already took back,
    one set to 0 by hand, and a month that is approved are left alone. Preview changes nothing."""
    from app.models import Lead, Payment, User
    from app.services.clock import local

    rows = list(await db.scalars(select(Accrual).where(
        Accrual.kind.in_(NORM_KINDS), Accrual.period >= period_of(NORM_FROM)).order_by(Accrual.id)))
    closed = {(p.period, p.branch_id) for p in await db.scalars(select(PayrollPeriod).where(PayrollPeriod.status != "draft"))}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({a.user_id for a in rows})))).all()) if rows else {}
    out = {"from": NORM_FROM.isoformat(), "facts": 0, "changed": 0, "before": 0, "after": 0, "by_person": {}, "lines": [], "skipped": []}
    seen: dict[tuple[int, str, date], int] = {}
    for a in rows:
        if a.day is None:  # written before the day was kept: the day of the trial lesson, the day of the payment
            when = None
            if a.kind == "trial_visit" and a.ref_type == "lead":
                when = await db.scalar(select(Lesson.starts_at).join(Lead, Lead.trial_lesson_id == Lesson.id).where(Lead.id == a.ref_id))
            elif a.kind == "sale" and a.ref_type == "payment":
                when = await db.scalar(select(Payment.paid_at).where(Payment.id == a.ref_id))
            a.day = local(when or a.created_at).date()
            if period_of(a.day) != a.period:
                a.day = local(a.created_at).date()
        if a.day < NORM_FROM:
            continue
        taken_back = await db.scalar(select(func.count()).select_from(Accrual).where(
            Accrual.user_id == a.user_id, Accrual.kind == "reversal", Accrual.ref_id == a.id))
        who = names.get(a.user_id) or f"№{a.user_id}"
        if taken_back or (a.amount == 0 and NORM_TEXT not in a.description):
            out["skipped"].append(f"{a.day:%d.%m} {who}: {a.description} (возврат или убрано вручную, не считается)")
            continue
        key = (a.user_id, a.kind, a.day)
        seen[key] = seen.get(key, 0) + 1
        out["facts"] += 1
        out["before"] += a.amount
        if seen[key] > DAILY_NORM or a.amount == 0:
            out["after"] += a.amount
            continue
        if (a.period, a.branch_id) in closed or a.fixed_by:
            out["after"] += a.amount
            out["skipped"].append(f"{a.day:%d.%m} {who}: {a.description} (месяц утверждён или сумма исправлена вручную)")
            continue
        out["changed"] += 1
        out["by_person"][who] = out["by_person"].get(who, 0) - a.amount
        out["lines"].append(f"{a.day:%d.%m} {who}: {a.description}: {a.amount} -> 0")
        a.amount = 0
        a.description = f"{a.description} ({NORM_TEXT})"[:255]
    out["diff"] = out["after"] - out["before"]
    if commit:
        await db.commit()
    else:
        await db.rollback()
    out["applied"] = commit
    return out
