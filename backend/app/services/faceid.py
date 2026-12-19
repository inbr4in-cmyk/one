"""Face ID reports in the timesheet (owner, 09.12.2026).

The door device of a branch gives a month's report «Отчет об исходных записях»: person id, name, time of every pass.
It is loaded on the timesheet page. From it the programme takes, for every staff member:
  - the days he was at work (the timesheet's «Работал»; the salary of those on an оклад is paid by these days);
  - for a teacher, the first pass of the day against his lessons of that day in this branch:
      came after the start of a lesson → the lesson is held but pays nothing (no rate, no per-student extra);
      came 1–5 minutes before his first lesson of the day → a fine (rate «teacher_late_fine», 500);
      came an hour or more after the start → most likely a forgotten pass: shown «проверить», nothing is taken;
      a day with lessons and no pass at all → shown, nothing is taken;
      lessons in a room marked «вне филиала» (another address, online) are not checked.
The device's names are typed in by hand, so a person is tied to a staff member once (by name when it is clear,
otherwise by the administrator) and found by the device's id afterwards."""
import html
import math
import re
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Accrual, FaceEvent, FacePerson, Group, Lesson, Room, StaffDay, User, UserBranch
from app.models.learning import LessonStatus
from app.services.clock import SCHOOL_TZ, local, period_of, today
from app.services.payroll import accrue_once, accrue_salary, month_days, period_locked
from app.services.values import rate

LATE_FINE = "late_fine"
FINE_WINDOW = timedelta(minutes=5)   # 10:55–10:59 before an 11:00 lesson
EARLY = timedelta(minutes=15)        # the teacher is expected a quarter of an hour before the lesson
DOUBT_MIN = 60
MAX_EVENTS = 20000

_FOLD = str.maketrans("ёәіїұүқғңөһ", "еаииуукгнох")


class BadReport(ValueError):
    pass


def parse(data: bytes) -> list[tuple[str, str, datetime]]:
    """The device's report (an HTML table saved as .xls) → (person id, name, time). Times are the school's."""
    text = data.decode("utf-8", errors="replace")
    if "<td" not in text.lower():
        raise BadReport("Это не отчёт Face ID: нужен файл «Отчет об исходных записях» с устройства")
    head, cells = None, []
    for tr in re.split(r"<tr[^>]*>", text, flags=re.I)[1:]:
        row = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
        if head is None:
            if "Время" in row and "Имя" in row:
                head = row
            continue
        cells.extend(row)
    if head is None:
        raise BadReport("В файле нет столбцов «Имя» и «Время»")
    i_name, i_at = head.index("Имя"), head.index("Время")
    i_id = next((i for i, h in enumerate(head) if h.startswith("Идентификатор")), None)
    if i_id is None:
        raise BadReport("В файле нет столбца «Идентификатор человека»")
    out, n = [], len(head)
    for k in range(0, len(cells) - len(cells) % n, n):
        row = cells[k:k + n]
        try:
            at = datetime.strptime(row[i_at], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SCHOOL_TZ)
        except ValueError:
            continue
        pid, name = row[i_id].lstrip("'").strip()[:32], " ".join(row[i_name].split())[:120]
        if pid and name:
            out.append((pid, name, at))
    if not out:
        raise BadReport("В файле нет ни одной отметки")
    if len(out) > MAX_EVENTS:
        raise BadReport("Слишком большой файл: загрузите отчёт за один месяц")
    return out


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^a-zа-я]+", name.lower().translate(_FOLD)) if len(t) >= 3]


def _same(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)))


def match(name: str, staff: list[tuple[int, str]]) -> int | None:
    """The staff member the device's name means: two words agree (in any order, «Аид» = «Аида»), and only one such."""
    want = _tokens(name)
    best = []
    for uid, full in staff:
        have = _tokens(full)
        hit = sum(1 for w in want if any(_same(w, h) for h in have))
        if hit >= 2:
            best.append((hit, uid))
    best.sort(reverse=True)
    if not best or (len(best) > 1 and best[0][0] == best[1][0]):
        return None
    return best[0][1]


async def _staff(db: AsyncSession, branch_id: int) -> list[tuple[int, str]]:
    return [(i, n) for i, n in (await db.execute(
        select(User.id, User.full_name).join(UserBranch, UserBranch.user_id == User.id)
        .where(UserBranch.branch_id == branch_id, User.kind == "staff", User.archived_at.is_(None)).order_by(User.full_name))).all()]


async def load(db: AsyncSession, branch_id: int, data: bytes) -> dict:
    events = parse(data)
    staff = await _staff(db, branch_id)
    people = {p.device_id: p for p in await db.scalars(select(FacePerson).where(FacePerson.branch_id == branch_id))}
    taken = {p.user_id for p in people.values() if p.user_id}
    for pid, name in dict((e[0], e[1]) for e in events).items():
        p = people.get(pid)
        if p is None:
            uid = match(name, staff)
            if uid in taken:
                uid = None
            p = FacePerson(branch_id=branch_id, device_id=pid, name=name, user_id=uid)
            db.add(p)
            people[pid] = p
            if uid:
                taken.add(uid)
        elif p.name != name:
            p.name = name
    await db.flush()
    before = await db.scalar(select(func.count()).select_from(FaceEvent).where(FaceEvent.branch_id == branch_id))
    rows = [{"person_id": people[pid].id, "branch_id": branch_id, "at": at, "day": at.date()} for pid, _, at in events]
    for k in range(0, len(rows), 1000):
        await db.execute(insert(FaceEvent).values(rows[k:k + 1000]).on_conflict_do_nothing(constraint="face_events_person_id_at_key"))
    after = await db.scalar(select(func.count()).select_from(FaceEvent).where(FaceEvent.branch_id == branch_id))
    days = sorted({at.date() for _, _, at in events})
    return {"events": len(events), "added": after - before, "from": days[0].isoformat(), "to": days[-1].isoformat(),
            "period": period_of(days[-1]), "people": len({e[0] for e in events}),
            "unmatched": sum(1 for pid in {e[0] for e in events} if people[pid].user_id is None)}


async def report(db: AsyncSession, branch_id: int, period: str) -> dict:
    """What the loaded passes mean for the month. Reads only."""
    days = month_days(period)
    people = list(await db.scalars(select(FacePerson).where(FacePerson.branch_id == branch_id).order_by(FacePerson.name)))
    passes: dict[int, dict[date, list[datetime]]] = {}
    for pid, at, day in (await db.execute(
            select(FaceEvent.person_id, FaceEvent.at, FaceEvent.day).where(
                FaceEvent.branch_id == branch_id, FaceEvent.day >= days[0], FaceEvent.day <= days[-1]).order_by(FaceEvent.at))).all():
        passes.setdefault(pid, {}).setdefault(day, []).append(at)
    names = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_([p.user_id for p in people if p.user_id] or [0])))).all())
    fine = await rate(db, "teacher_late_fine", days[0])
    by_user = {p.user_id: p for p in people if p.user_id}
    from app.services.clock import at_local
    from datetime import time

    lessons = list((await db.execute(
        select(Lesson, Group.name).outerjoin(Group, Group.id == Lesson.group_id).join(Room, Room.id == Lesson.room_id).where(
            Lesson.branch_id == branch_id, Room.off_site.is_(False), Lesson.starts_at >= at_local(days[0], time(0)),
            Lesson.starts_at < at_local(days[-1] + timedelta(days=1), time(0)), Lesson.status != LessonStatus.CANCELLED,
            Lesson.attendance_marked_at.is_not(None)).order_by(Lesson.starts_at))).all())
    pay = dict((await db.execute(select(Accrual.ref_id, Accrual.amount).where(
        Accrual.kind == "lesson", Accrual.ref_type == "lesson", Accrual.ref_id.in_([x.id for x, _ in lessons] or [0])))).all())
    fined = set((await db.scalars(select(Accrual.ref_id).where(
        Accrual.kind == LATE_FINE, Accrual.ref_type == "lesson", Accrual.ref_id.in_([x.id for x, _ in lessons] or [0])))).all())
    found: dict[int, list[dict]] = {}
    first_seen: set[tuple[int, date]] = set()
    for les, gname in lessons:
        uid = les.actual_teacher_id or les.teacher_id
        p = by_user.get(uid)
        if p is None:
            continue
        day = local(les.starts_at).date()
        first = (uid, day) not in first_seen
        first_seen.add((uid, day))
        seen = passes.get(p.id, {}).get(day)
        row = {"lesson_id": les.id, "day": day.isoformat(), "starts": f"{local(les.starts_at):%H:%M}",
               "group": gname or ("Support" if les.is_support else "Индивидуально"), "came": None, "kind": "none",
               "minutes": None, "pay": pay.get(les.id, 0), "applied": False}
        if seen:
            came = seen[0]
            row["came"] = f"{local(came):%H:%M}"
            gap = les.starts_at - came
            if gap <= timedelta(0):
                row["minutes"] = max(1, math.ceil(-gap.total_seconds() / 60))
                # an hour and more after the start of a held lesson is most likely a forgotten pass at the door:
                # shown for a look, nothing is taken
                row["kind"] = "check" if row["minutes"] >= DOUBT_MIN else "late"
                row["applied"] = les.teacher_late_min is not None
            elif first and gap <= FINE_WINDOW:
                row["kind"], row["minutes"] = "fine", math.ceil(gap.total_seconds() / 60)
                row["applied"] = les.id in fined
            elif first and gap < EARLY:
                row["kind"], row["minutes"] = "close", math.ceil(gap.total_seconds() / 60)
            else:
                row["kind"] = "ok"
        found.setdefault(uid, []).append(row)
    marks: dict[int, set[date]] = {}
    for uid, d in (await db.execute(select(StaffDay.user_id, StaffDay.day).where(
            StaffDay.user_id.in_(list(by_user) or [0]), StaffDay.day >= days[0], StaffDay.day <= days[-1]))).all():
        marks.setdefault(uid, set()).add(d)
    out = []
    for p in people:
        mine = passes.get(p.id, {})
        rows = found.get(p.user_id, []) if p.user_id else []
        late = [r for r in rows if r["kind"] == "late"]
        fines = [r for r in rows if r["kind"] == "fine"]
        out.append({
            "person_id": p.id, "device_id": p.device_id, "name": p.name, "user_id": p.user_id,
            "user_name": names.get(p.user_id), "days": len(mine),
            "new_days": len(set(mine) - marks.get(p.user_id, set())) if p.user_id else 0,
            "late": len(late), "late_lost": sum(r["pay"] for r in late if not r["applied"]),
            "fines": len(fines), "fine_sum": len(fines) * fine,
            "no_pass": sum(1 for r in rows if r["kind"] == "none"), "check": sum(1 for r in rows if r["kind"] == "check"),
            "lessons": [r for r in rows if r["kind"] in ("late", "fine", "close", "none", "check")],
        })
    return {"period": period, "branch_id": branch_id, "fine": fine, "people": out,
            "events": sum(len(v) for m in passes.values() for v in m.values()),
            "staff": [{"id": i, "full_name": n} for i, n in await _staff(db, branch_id)],
            "locked": await period_locked(db, period, branch_id),
            "todo": sum(1 for p in out for r in p["lessons"] if r["kind"] in ("late", "fine") and not r["applied"])
                    + sum(p["new_days"] for p in out)}


async def apply(db: AsyncSession, branch_id: int, period: str, actor_id: int | None) -> dict:
    """Writes what the report shows: unpaid late lessons, fines, the days at work. Running it again changes nothing;
    a pass report loaded later (or a person tied to another staff member) takes back what no longer holds."""
    from app.modules.academics.router import accrue_for_lesson

    rep = await report(db, branch_id, period)
    days = month_days(period)
    out = {"late": 0, "fines": 0, "days": 0, "undone": 0}
    want_late: dict[int, int] = {}
    want_fine: dict[int, tuple[int, dict]] = {}
    for p in rep["people"]:
        for r in p["lessons"]:
            if r["kind"] == "late":
                want_late[r["lesson_id"]] = r["minutes"]
            elif r["kind"] == "fine":
                want_fine[r["lesson_id"]] = (p["user_id"], r)
    from app.services.clock import at_local
    from datetime import time

    scope = list(await db.scalars(select(Lesson).where(
        Lesson.branch_id == branch_id, Lesson.starts_at >= at_local(days[0], time(0)),
        Lesson.starts_at < at_local(days[-1] + timedelta(days=1), time(0)))))
    for les in scope:
        want = want_late.get(les.id)
        if les.teacher_late_min != want:
            out["late" if want is not None else "undone"] += 1
            les.teacher_late_min = want
            await db.flush()
            await accrue_for_lesson(db, les, actor_id, chain=False)
    ids = [x.id for x in scope]
    for a in await db.scalars(select(Accrual).where(Accrual.kind == LATE_FINE, Accrual.ref_type == "lesson",
                                                    Accrual.ref_id.in_(ids or [0]))):
        if a.ref_id not in want_fine or want_fine[a.ref_id][0] != a.user_id:
            await db.delete(a)
            out["undone"] += 1
    await db.flush()
    for lid, (uid, r) in want_fine.items():
        d = date.fromisoformat(r["day"])
        if await accrue_once(db, user_id=uid, kind=LATE_FINE, amount=-abs(rep["fine"]), ref=("lesson", lid), on=d,
                             branch_id=branch_id, created_by=actor_id,
                             description=f"Штраф: пришёл в {r['came']}, за {r['minutes']} мин до урока {r['group']} {d:%d.%m} в {r['starts']} (Face ID)"):
            out["fines"] += 1
    # the days at work: a day with a pass is «Работал» unless the administrator has marked that day already
    for p in rep["people"]:
        if not p["user_id"]:
            continue
        have = set((await db.scalars(select(StaffDay.day).where(
            StaffDay.user_id == p["user_id"], StaffDay.day >= days[0], StaffDay.day <= days[-1]))).all())
        came = set((await db.scalars(select(FaceEvent.day).where(
            FaceEvent.person_id == p["person_id"], FaceEvent.day >= days[0], FaceEvent.day <= days[-1]))).all())
        for d in sorted(came - have):
            if d <= today():
                db.add(StaffDay(user_id=p["user_id"], branch_id=branch_id, day=d, status="work", created_by=actor_id))
                out["days"] += 1
        await db.flush()
        u = await db.get(User, p["user_id"])
        if u is not None:
            await accrue_salary(db, u, period)
    return out


async def forget(db: AsyncSession, branch_id: int, period: str) -> int:
    """Removes the passes of a month (a wrong file was loaded). What was applied is taken back by `apply` after it."""
    days = month_days(period)
    res = await db.execute(delete(FaceEvent).where(FaceEvent.branch_id == branch_id, FaceEvent.day >= days[0],
                                                   FaceEvent.day <= days[-1]))
    return res.rowcount or 0
