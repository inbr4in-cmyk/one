"""«Школа не работает» (owner's ТЗ 01.01.2027): days off, holidays and vacations.

A mark cancels the planned, unmarked lessons of its days (for the school or one branch) and keeps them, so lifting the
mark brings exactly those back. A cancelled lesson is never charged, never paid and needs no attendance, so the
reminders, the dashboards and payroll leave these days alone by themselves. The course plan moves on its own too: a
topic is taken by the next lesson that is held.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Branch, Lesson, SchoolClosure, Setting, Student, StudentGuardian, Task, TaskAssignee
from app.models.learning import LessonStatus, StudentStatus
from app.models.work import TaskStatus
from app.services.clock import at_local, local, now

KINDS = {"weekend": "Выходной", "holiday": "Праздник", "vacation": "Каникулы"}

# Kazakhstan's official holidays with fixed dates (month, day, days, name). Kurban ait moves every year: not here.
KZ_HOLIDAYS = [
    (1, 1, 2, "Новый год"), (1, 7, 1, "Православное Рождество"), (3, 8, 1, "Международный женский день"),
    (3, 21, 3, "Наурыз мейрамы"), (5, 1, 1, "Праздник единства народа Казахстана"), (5, 7, 1, "День защитника Отечества"),
    (5, 9, 1, "День Победы"), (7, 6, 1, "День столицы"), (8, 30, 1, "День Конституции"), (10, 25, 1, "День Республики"),
    (12, 16, 1, "День Независимости"),
]


def label(c: SchoolClosure) -> str:
    return f"{KINDS.get(c.kind, c.kind)}: {c.reason}"


def span(d1: date, d2: date) -> str:
    return f"{d1:%d.%m}" if d1 == d2 else f"с {d1:%d.%m} по {d2:%d.%m}"


async def active(db: AsyncSession, d1: date, d2: date, branches: set[int] | None = None) -> list[SchoolClosure]:
    """Marks that touch the days; `branches` narrows to the whole-school marks and those of the branches."""
    q = select(SchoolClosure).where(SchoolClosure.removed_at.is_(None), SchoolClosure.date_from <= d2, SchoolClosure.date_to >= d1)
    if branches is not None:
        q = q.where(or_(SchoolClosure.branch_id.is_(None), SchoolClosure.branch_id.in_(branches or {0})))
    return list(await db.scalars(q.order_by(SchoolClosure.date_from, SchoolClosure.id)))


async def by_day(db: AsyncSession, d1: date, d2: date, branch_id: int | None) -> dict[date, SchoolClosure]:
    """Closed days of a branch (the school's marks count for every branch)."""
    out: dict[date, SchoolClosure] = {}
    for c in await active(db, d1, d2, {branch_id} if branch_id else set()):
        d = max(c.date_from, d1)
        while d <= min(c.date_to, d2):
            out.setdefault(d, c)
            d += timedelta(days=1)
    return out


async def closed(db: AsyncSession, day: date, branch_id: int | None) -> SchoolClosure | None:
    return (await by_day(db, day, day, branch_id)).get(day)


async def refuse_if_closed(db: AsyncSession, starts_at: datetime, branch_id: int | None) -> None:
    """A lesson by hand on a closed day: the program warns and does not create it."""
    from app.core.errors import conflict

    d = local(starts_at).date()
    if c := await closed(db, d, branch_id):
        raise conflict(f"Школа не работает {d:%d.%m}: {label(c)}. Сначала снимите отметку в расписании")


def _lessons(d1: date, d2: date, branch_id: int | None, branches: set[int] | None = None,
             teacher_id: int | None = None, group_id: int | None = None):
    q = select(Lesson).where(Lesson.status == LessonStatus.PLANNED, Lesson.attendance_marked_at.is_(None),
                             Lesson.starts_at >= at_local(d1, time(0)), Lesson.starts_at < at_local(d2 + timedelta(days=1), time(0)))
    if branch_id:
        q = q.where(Lesson.branch_id == branch_id)
    elif branches is not None:
        q = q.where(Lesson.branch_id.in_(branches or {0}))
    if teacher_id:
        q = q.where(or_(Lesson.teacher_id == teacher_id, Lesson.actual_teacher_id == teacher_id))
    if group_id:
        q = q.where(Lesson.group_id == group_id)
    return q.order_by(Lesson.starts_at)


async def preview(db: AsyncSession, d1: date, d2: date, branch_id: int | None, branches: set[int] | None = None,
                  teacher_id: int | None = None, group_id: int | None = None) -> dict:
    """How many lessons would be cancelled, by day and branch."""
    names = dict((await db.execute(select(Branch.id, Branch.name))).all())
    cnt: dict[tuple[date, int], int] = defaultdict(int)
    for x in await db.scalars(_lessons(d1, d2, branch_id, branches, teacher_id, group_id)):
        cnt[(local(x.starts_at).date(), x.branch_id)] += 1
    rows = [{"day": d, "branch_id": b, "branch": names.get(b) or "", "lessons": n} for (d, b), n in sorted(cnt.items())]
    return {"rows": rows, "total": sum(cnt.values())}


async def apply(db: AsyncSession, c: SchoolClosure) -> int:
    n = 0
    why = label(c)[:255]
    for x in await db.scalars(_lessons(c.date_from, c.date_to, c.branch_id)):
        x.status, x.cancel_reason, x.closure_id = LessonStatus.CANCELLED, why, c.id
        n += 1
    c.lessons = n
    await db.flush()
    return n


async def lift(db: AsyncSession, c: SchoolClosure, actor_id: int) -> tuple[int, int]:
    """Lifts the mark: the lessons it cancelled are planned again (a slot taken since then stays with the new lesson)."""
    back = busy = 0
    for x in list(await db.scalars(select(Lesson).where(Lesson.closure_id == c.id, Lesson.status == LessonStatus.CANCELLED))):
        try:
            async with db.begin_nested():
                x.status, x.cancel_reason, x.closure_id = LessonStatus.PLANNED, None, None
                await db.flush()
            back += 1
        except IntegrityError:
            busy += 1
    c.removed_at, c.removed_by = now(), actor_id
    await db.flush()
    return back, busy


async def resume_day(db: AsyncSession, c: SchoolClosure) -> date:
    """The first working day after the mark: not a Sunday and not under another mark."""
    d = c.date_to + timedelta(days=1)
    closed_days = await by_day(db, d, d + timedelta(days=60), c.branch_id)
    while d.weekday() == 6 or d in closed_days:
        d += timedelta(days=1)
    return d


def notice_text(c: SchoolClosure, branch: str | None, resume: date) -> str:
    where = f" (филиал {branch})" if branch else ""
    return (f"{label(c)}. Школа не работает {span(c.date_from, c.date_to)}{where}. "
            f"Уроки продолжаются с {resume:%d.%m}. С баланса за эти дни ничего не списывается.")


async def notify(db: AsyncSession) -> int:
    """After a mark is saved: one message to each student and parent of the branch (or school) in the chat
    «One English — уведомления», with a push. The school never writes first in WhatsApp."""
    from app.services.chats import school_notice
    from app.services.messaging import notify_user

    sent = 0
    today = local(now()).date()
    for c in list(await db.scalars(select(SchoolClosure).where(SchoolClosure.removed_at.is_(None), SchoolClosure.notified_at.is_(None)))):
        c.notified_at = now()
        if c.date_to < today:
            continue
        branch = await db.get(Branch, c.branch_id) if c.branch_id else None
        text = notice_text(c, branch.name if branch else None, await resume_day(db, c))
        q = select(Student).where(Student.status.in_((StudentStatus.ACTIVE, StudentStatus.FROZEN, StudentStatus.TRIAL)),
                                  Student.archived_at.is_(None))
        if c.branch_id:
            q = q.where(Student.branch_id == c.branch_id)
        done: set[int] = set()
        for s in await db.scalars(q):
            ids = [s.user_id] if s.user_id else []
            ids += list(await db.scalars(select(StudentGuardian.user_id).where(StudentGuardian.student_id == s.id)))
            for uid in ids:
                if uid in done:
                    continue
                done.add(uid)
                await school_notice(db, uid, text, s.branch_id)
                await notify_user(db, uid, "news", text[:120])
                sent += 1
    await db.flush()
    return sent


def holidays(year: int) -> list[tuple[date, date, str]]:
    return [(date(year, m, d), date(year, m, d) + timedelta(days=n - 1), name) for m, d, n, name in KZ_HOLIDAYS]


async def ask(db: AsyncSession, t: datetime) -> int:
    """3 days before each official holiday: a task for the administrators only «Школа работает или отдыхает?»."""
    from app.services.retention import _with_role  # noqa: PLC2701
    from app.models import Role

    d = local(t).date()
    row = await db.scalar(select(Setting).where(Setting.key == "closure_ask"))
    seen = dict(((row.value or {}).get("v") or {})) if row else {}
    admins = sorted({uid for uid, _ in await _with_role(db, Role.code == "branch_admin")}) or \
        sorted({uid for uid, _ in await _with_role(db, Role.code == "owner")})
    n = 0
    for d1, d2, name in holidays(d.year) + holidays(d.year + 1):
        if d1 - timedelta(days=3) != d or seen.get(d1.isoformat()) or not admins:
            continue
        seen[d1.isoformat()] = d.isoformat()
        if await active(db, d1, d2, set()):  # the school already marked these days
            continue
        task = Task(title=f"{span(d1, d2).capitalize()} праздник ({name}). Школа работает или отдыхает?"[:255],
                    description="Если школа отдыхает, отметьте дни в расписании: нажмите на дату сверху, окно «Школа не работает».",
                    creator_id=admins[0], due_at=at_local(d1 - timedelta(days=1), time(18, 0)), status=TaskStatus.NEW,
                    auto_kind="closure_ask", link_type="closure_ask", link_id=int(f"{d1:%Y%m%d}{(d2 - d1).days + 1}"),
                    extra={"date_from": d1.isoformat(), "date_to": d2.isoformat(), "name": name})
        db.add(task)
        await db.flush()
        for u in admins:
            db.add(TaskAssignee(task_id=task.id, user_id=u))
        n += 1
    if row is None:
        db.add(Setting(key="closure_ask", value={"v": seen}))
    else:
        row.value = {"v": seen}
    await db.flush()
    return n


async def tick(db: AsyncSession, t: datetime | None = None) -> dict:
    t = t or now()
    out = {"notified": await notify(db)}
    if local(t).time() >= time(9, 0):
        out["asked"] = await ask(db, t)
    return out
