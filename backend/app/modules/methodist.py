"""Methodist dashboard (owner's ТЗ, 15.12.2026): one screen of what needs action about teachers, students, groups
and tests. Every number on the screen is the length of a list sent with it, so a click always shows exactly those
rows. The dashboard only reads and counts; the methodist writes nothing here except her marks (called the parents,
the decision about a low score) and the thresholds. Teachers write the parent feedback from the student's card.
"""

import io
import math
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import and_, func, or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.schemas import In
from app.models import (
    Attempt, Attendance, Branch, Freeze, Group, GroupMember, Lesson, Level, MethodistMark, OldTestScore, ParentFeedback,
    Payment, Role, ScheduleRule, Setting, Student, StudentGuardian, Task, TaskAssignee, TaskComment, Test,
    TestSession, User, UserRole,
)
from app.models.learning import LessonStatus, StudentStatus
from app.models.work import TaskStatus
from app.modules.students.scope import get_student_scoped
from app.services import plan, retention
from app.services.clock import local, local_range, now, today

router = APIRouter(tags=["methodist"])

DEFAULTS = {
    "attendance_hours": 2,  # attendance marked later than this after the lesson's end = not on time
    "tests_days": 3,  # «тесты в ближайшие дни»
    "results_days": 2,  # a test without results for longer than this
    "absence_limit": 3,  # more than this many absences in a month
    "plan_late": 2,  # behind by this many lessons = «Отстаёт»
    "plan_far": 4,  # behind by this many = «Сильно отстаёт»
    "plan_ahead": 2,  # ahead by this many = «Опережает»
    "wait_days": 7,  # waits for a group longer than this = red
    "feedback_red_day": 25,  # from this day of the month the missing parent feedback is red
    "feedback_age_min": 6,
    "feedback_age_max": 16,
}
SETTING = "methodist"
# Owner, 28.11.2026 (app.modules.assessment.sessions.THRESHOLDS): below this share of the points is the red zone.
THRESHOLDS = {"progress": 67, "final": 60}
DECISIONS = {"retake": "Пересдача", "support": "Доп. занятие с support teacher", "repeat": "Повтор уровня",
             "transfer": "Перевод в другую группу"}
MARK_STATUSES = {"new": "Новый", "work": "В работе", "closed": "Закрыт"}
METHODS = {"call": "Звонок", "whatsapp": "WhatsApp", "meeting": "Встреча"}
TASK_LABELS = {TaskStatus.NEW: "Новая", TaskStatus.IN_PROGRESS: "В работе", TaskStatus.REVIEW: "Выполнена учителем",
               TaskStatus.DONE: "Закрыта"}
TEACHING = ("group", "duo", "individual")


async def thresholds(db) -> dict:
    s = await db.scalar(select(Setting).where(Setting.key == SETTING))
    v = (s.value or {}).get("v") if s else None
    return {**DEFAULTS, **(v if isinstance(v, dict) else {})}


def _d(x: date | datetime | None) -> str | None:
    if x is None:
        return None
    return (local(x) if isinstance(x, datetime) else x).strftime("%d.%m.%Y")


def _dt(x: datetime | None) -> str | None:
    return local(x).strftime("%d.%m.%Y %H:%M") if x else None


def _age(b: date | None, on: date) -> int | None:
    if not b:
        return None
    return on.year - b.year - ((on.month, on.day) < (b.month, b.day))


def _color(n: int, yellow: int, red: int) -> str:
    return "red" if n >= red else "yellow" if n >= yellow else "green"


def _list(title: str, cols: list[tuple[str, str]], rows: list[dict]) -> dict:
    return {"title": title, "cols": [{"key": k, "title": t} for k, t in cols], "rows": rows}


def _month(d: date) -> tuple[date, date]:
    first = d.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return first, nxt - timedelta(days=1)


class Ctx:
    """The filters as the person may use them."""

    def __init__(self, actor: Actor, branch_id, date_from, date_to, teacher_id, level_id, group_id, module: str = "methodist"):
        allowed = actor.branches_for(module, "view")
        if branch_id is not None and allowed is not None and branch_id not in allowed:
            raise forbidden("Нет доступа к этому филиалу")
        self.branches = {branch_id} if branch_id else allowed  # None = all
        self.today = today()
        self.date_to = min(date_to or self.today, self.today + timedelta(days=366))
        self.date_from = date_from or self.date_to.replace(day=1)
        if self.date_from > self.date_to:
            raise bad_request("Начало периода позже конца")
        self.start, self.end = local_range(self.date_from, self.date_to)
        self.teacher_id, self.level_id, self.group_id = teacher_id, level_id, group_id
        self.narrow = bool(teacher_id or level_id or group_id)
        self.contacts = actor.can("students", "view_contacts")

    def branch_ok(self, col):
        return col.in_(self.branches) if self.branches is not None else True


async def _groups(db, c: Ctx) -> list[Group]:
    q = select(Group).where(Group.archived_at.is_(None), Group.status != "finished", Group.kind.in_(TEACHING),
                            c.branch_ok(Group.branch_id))
    if c.teacher_id:
        q = q.where(Group.teacher_id == c.teacher_id)
    if c.level_id:
        q = q.where(Group.level_id == c.level_id)
    if c.group_id:
        q = q.where(Group.id == c.group_id)
    return list(await db.scalars(q.order_by(Group.name)))


async def _names(db, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}


async def _parent_phones(db, c: Ctx, sids) -> dict[int, str]:
    if not c.contacts or not sids:
        return {}
    out: dict[int, str] = {}
    for sid, ph, name in (await db.execute(
            select(StudentGuardian.student_id, User.phone, User.full_name).join(User, User.id == StudentGuardian.user_id)
            .where(StudentGuardian.student_id.in_(set(sids))).order_by(StudentGuardian.id))).all():
        out.setdefault(sid, f"{ph or ''} {name or ''}".strip())
    return out


async def _student_groups(db, sids) -> dict[int, tuple[int, str, int, int | None]]:
    """student → (group id, group name, teacher id, level id) of an open membership."""
    out = {}
    if not sids:
        return out
    for sid, gid, gname, tid, lvl in (await db.execute(
            select(GroupMember.student_id, Group.id, Group.name, Group.teacher_id, Group.level_id)
            .join(Group, Group.id == GroupMember.group_id)
            .where(GroupMember.student_id.in_(set(sids)), GroupMember.left_on.is_(None), Group.archived_at.is_(None),
                   Group.kind.in_(TEACHING)).order_by(GroupMember.joined_on))).all():
        out[sid] = (gid, gname, tid, lvl)
    return out


# ---------- 1. teacher tasks ----------
async def _tasks(db, c: Ctx) -> dict:
    teachers = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "teacher")
    q = (select(Task, TaskAssignee.user_id).join(TaskAssignee, TaskAssignee.task_id == Task.id)
         .where(Task.archived_at.is_(None), Task.auto_kind.is_(None), Task.status != TaskStatus.CANCELLED,
                TaskAssignee.user_id.in_(teachers),
                or_(Task.status != TaskStatus.DONE, Task.done_at >= c.start),
                or_(Task.branch_id.is_(None), c.branch_ok(Task.branch_id))))
    if c.teacher_id:
        q = q.where(TaskAssignee.user_id == c.teacher_id)
    rows = (await db.execute(q.order_by(Task.due_at.nulls_last(), Task.id))).all()
    names = await _names(db, {u for _, u in rows} | {t.creator_id for t, _ in rows})
    tids = {t.id for t, _ in rows}
    last = {}
    if tids:
        for tid, text in (await db.execute(select(TaskComment.task_id, TaskComment.text).where(TaskComment.task_id.in_(tids))
                                           .order_by(TaskComment.at))).all():
            last[tid] = text
    t_now = now()
    out, per = [], {}
    for t, uid in rows:
        returned = bool((t.extra or {}).get("returned")) and t.status in (TaskStatus.NEW, TaskStatus.IN_PROGRESS)
        overdue = bool(t.due_at and t.due_at < t_now and t.status in (TaskStatus.NEW, TaskStatus.IN_PROGRESS))
        late_days = (c.today - local(t.due_at).date()).days if overdue else 0
        out.append({"_id": t.id, "_link": f"/tasks/{t.id}", "_red": overdue, "teacher": names.get(uid), "title": t.title,
                    "creator": names.get(t.creator_id), "created": _d(t.created_at), "due": _d(t.due_at),
                    "status": "Возвращена на доработку" if returned else TASK_LABELS.get(t.status, t.status),
                    "late_days": late_days, "comment": (last.get(t.id) or "")[:200] or None,
                    "_open": t.status != TaskStatus.DONE, "_overdue": overdue})
        p = per.setdefault(uid, {"teacher": names.get(uid), "open": 0, "overdue": 0, "closed": 0, "in_time": 0})
        if t.status == TaskStatus.DONE:
            if t.done_at and t.done_at < c.end:
                p["closed"] += 1
                p["in_time"] += int(not t.due_at or t.done_at <= t.due_at)
        else:
            p["open"] += 1
            p["overdue"] += int(overdue)
    cols = [("teacher", "Учитель"), ("title", "Задача"), ("creator", "Кто поставил"), ("created", "Дата постановки"),
            ("due", "Срок"), ("status", "Статус"), ("late_days", "Дней просрочки"), ("comment", "Комментарий")]
    summary = [{"teacher": p["teacher"], "open": p["open"], "overdue": p["overdue"], "closed": p["closed"],
                "in_time": f"{round(100 * p['in_time'] / p['closed'])}%" if p["closed"] else "—", "_red": p["overdue"] > 0}
               for p in sorted(per.values(), key=lambda p: (-p["overdue"], p["teacher"] or ""))]
    open_ = [r for r in out if r["_open"]]
    over = [r for r in out if r["_overdue"]]
    return {"open": len(open_), "overdue": len(over), "lists": {
        "tasks_open": _list("Открытые задачи учителей", cols, open_),
        "tasks_overdue": _list("Просроченные задачи", cols, over),
        "tasks_all": _list("Задачи учителей за период", cols, out),
        "tasks_teachers": _list("Задачи по учителям", [("teacher", "Учитель"), ("open", "Открытых"), ("overdue", "Просроченных"),
                                                      ("closed", "Закрыто за период"), ("in_time", "% в срок")], summary)}}


# ---------- 2. students ----------
async def _students(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    q = select(Student).where(Student.archived_at.is_(None), c.branch_ok(Student.branch_id))
    if c.teacher_id or c.group_id:
        q = q.where(Student.id.in_(select(GroupMember.student_id).where(GroupMember.group_id.in_([g.id for g in groups]))))
    elif c.level_id:
        q = q.where(or_(Student.level_id == c.level_id, Student.id.in_(
            select(GroupMember.student_id).where(GroupMember.group_id.in_([g.id for g in groups]), GroupMember.left_on.is_(None)))))
    studs = list(await db.scalars(q.order_by(Student.full_name)))
    sids = [s.id for s in studs]
    frozen_now = set(await db.scalars(select(Freeze.student_id).where(
        Freeze.student_id.in_(sids), Freeze.starts_on <= c.today,
        func.coalesce(Freeze.ended_early_on, Freeze.ends_on) >= c.today))) if sids else set()
    first_pay = dict((await db.execute(select(Payment.student_id, func.min(Payment.paid_at)).where(
        Payment.student_id.in_(sids), Payment.category == "course", Payment.amount > 0)
        .group_by(Payment.student_id))).all()) if sids else {}
    sg = await _student_groups(db, sids)
    levels = dict((await db.execute(select(Level.id, Level.name))).all())
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    teachers = await _names(db, {v[2] for v in sg.values()})
    phones = await _parent_phones(db, c, sids)
    left_since = dict((await db.execute(select(GroupMember.student_id, func.max(GroupMember.left_on))
                                        .where(GroupMember.student_id.in_(sids)).group_by(GroupMember.student_id))).all()) if sids else {}
    span = (c.date_to - c.date_from).days + 1
    p_start, p_end = local_range(c.date_from - timedelta(days=span), c.date_from - timedelta(days=1))

    def row(s: Student, when=None) -> dict:
        g = sg.get(s.id)
        return {"_id": s.id, "_link": f"/students/{s.id}", "name": s.full_name, "age": _age(s.birth_date, c.today),
                "group": g[1] if g else None, "level": levels.get((g[3] if g else None) or s.level_id),
                "teacher": teachers.get(g[2]) if g else None, "branch": branches.get(s.branch_id),
                "parent": phones.get(s.id), "since": _d(when)}

    buckets: dict[str, list[dict]] = {k: [] for k in ("active", "new", "frozen", "left", "waiting")}
    prev = {"new": 0, "left": 0}
    waiting = []
    for s in studs:
        fp = first_pay.get(s.id)
        if s.status == StudentStatus.LEFT:
            if s.left_at and c.start <= s.left_at < c.end:
                buckets["left"].append(row(s, s.left_at))
            elif s.left_at and p_start <= s.left_at < p_end:
                prev["left"] += 1
            continue
        if s.status == StudentStatus.FROZEN or (s.status == StudentStatus.ACTIVE and s.id in frozen_now):
            buckets["frozen"].append(row(s))
        elif s.status == StudentStatus.ACTIVE:
            buckets["active"].append(row(s, s.last_payment_at))
        elif s.status == StudentStatus.WAITING:
            since = max(local(s.created_at).date(), left_since.get(s.id) or date.min)
            days = (c.today - since).days
            r = row(s, since)
            r.update({"days": days, "_red": days > th["wait_days"], "_level_id": s.level_id, "_branch_id": s.branch_id})
            waiting.append(r)
        if fp and s.status in (StudentStatus.ACTIVE, StudentStatus.FROZEN):
            if c.start <= fp < c.end:
                buckets["new"].append(row(s, fp))
            elif p_start <= fp < p_end:
                prev["new"] += 1
    # groups of the same level with free places for those who wait
    free: dict[tuple[int, int], list[str]] = {}
    if waiting:
        counts = dict((await db.execute(select(GroupMember.group_id, func.count()).where(GroupMember.left_on.is_(None))
                                        .group_by(GroupMember.group_id))).all())
        for g in await db.scalars(select(Group).where(Group.archived_at.is_(None), Group.status != "finished",
                                                      Group.kind == "group", c.branch_ok(Group.branch_id))):
            if counts.get(g.id, 0) < (g.capacity or 12):
                free.setdefault((g.branch_id, g.level_id), []).append(f"{g.name} ({counts.get(g.id, 0)}/{g.capacity or 12})")
    for r in waiting:
        r["fits"] = ", ".join(free.get((r.pop("_branch_id"), r.pop("_level_id")), [])[:5]) or None
    waiting.sort(key=lambda r: -r["days"])
    buckets["waiting"] = waiting
    cols = [("name", "ФИО"), ("age", "Возраст"), ("group", "Группа"), ("level", "Уровень"), ("teacher", "Учитель"),
            ("branch", "Филиал"), ("parent", "Телефон родителя"), ("since", "Дата статуса")]
    titles = {"active": "Активные", "new": "Новые за период", "frozen": "На паузе", "left": "Ушли за период"}
    lists = {f"students_{k}": _list(t, cols, buckets[k]) for k, t in titles.items()}
    lists["students_total"] = _list("Всего (активные, на паузе, ждут группу)", cols,
                                    sorted(buckets["active"] + buckets["frozen"] + waiting, key=lambda r: r["name"]))
    lists["students_waiting"] = _list("Ждут группу", [("name", "Ученик"), ("age", "Возраст"), ("level", "Уровень"),
                                                      ("branch", "Филиал"), ("since", "Ждёт с"), ("days", "Ждёт, дней"),
                                                      ("fits", "Подходящие группы")], waiting)
    # breakdown by branch, teacher, level and group
    by: dict[str, dict[str, int]] = {"branch": {}, "teacher": {}, "level": {}, "group": {}}
    for r in lists["students_total"]["rows"]:
        for k in by:
            v = r.get(k) or "—"
            by[k][v] = by[k].get(v, 0) + 1
    long_wait = sum(1 for r in waiting if r.get("_red"))
    return {"total": len(lists["students_total"]["rows"]), "active": len(buckets["active"]), "new": len(buckets["new"]),
            "frozen": len(buckets["frozen"]), "left": len(buckets["left"]), "waiting": len(waiting), "long_wait": long_wait,
            "delta": {"new": len(buckets["new"]) - prev["new"], "left": len(buckets["left"]) - prev["left"]},
            "by": {k: sorted(v.items(), key=lambda x: -x[1])[:30] for k, v in by.items()}, "lists": lists}


# ---------- 3. attendance ----------
def _lesson_scope(c: Ctx, groups: list[Group]):
    gids = [g.id for g in groups]
    if c.narrow:
        return Lesson.group_id.in_(gids)
    clubs = select(Group.id).where(Group.kind == "club")
    return and_(c.branch_ok(Lesson.branch_id), or_(Lesson.group_id.is_(None), Lesson.group_id.not_in(clubs)))


async def _attendance(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    t_now = now()
    lag = timedelta(hours=th["attendance_hours"])
    base = and_(_lesson_scope(c, groups), Lesson.status != LessonStatus.CANCELLED, Lesson.is_trial.is_(False),
                Lesson.ends_at >= c.start, Lesson.ends_at < c.end, Lesson.ends_at <= t_now)
    rows = list(await db.scalars(select(Lesson).where(base).order_by(Lesson.starts_at)))
    gn = dict((await db.execute(select(Group.id, Group.name).where(Group.id.in_({x.group_id for x in rows if x.group_id})))).all()) if rows else {}
    names = await _names(db, {x.actual_teacher_id or x.teacher_id for x in rows})
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    unmarked, rate = [], {}
    for x in rows:
        tid = x.actual_teacher_id or x.teacher_id
        due = x.ends_at + lag
        late = (x.attendance_marked_at is None and due <= t_now) or (x.attendance_marked_at is not None and x.attendance_marked_at > due)
        r = rate.setdefault(tid, {"teacher": names.get(tid), "total": 0, "late": 0})
        r["total"] += 1
        r["late"] += int(late)
        if x.attendance_marked_at is None and x.status == LessonStatus.PLANNED and due <= t_now:
            unmarked.append({"_id": x.id, "_link": f"/attendance/{x.id}", "_red": True,
                             "when": f"{_d(x.starts_at)}, {local(x.starts_at):%H:%M}–{local(x.ends_at):%H:%M}",
                             "group": gn.get(x.group_id) or ("Support-урок" if x.is_support else "Индивидуально"),
                             "teacher": names.get(tid), "branch": branches.get(x.branch_id),
                             "hours": int((t_now - x.ends_at).total_seconds() // 3600)})
    unmarked.reverse()
    rating = [{"teacher": r["teacher"], "total": r["total"], "late": r["late"],
               "pct": f"{round(100 * r['late'] / r['total'])}%" if r["total"] else "—", "_red": r["late"] > 0}
              for r in sorted(rate.values(), key=lambda r: (-r["late"], r["teacher"] or ""))]
    return {"unmarked": len(unmarked), "lists": {
        "att_unmarked": _list("Посещаемость не отмечена", [("when", "Дата и время урока"), ("group", "Группа"), ("teacher", "Учитель"),
                                                           ("branch", "Филиал"), ("hours", "Просрочка, часов")], unmarked),
        "att_rating": _list("Отметка посещаемости по учителям", [("teacher", "Учитель"), ("total", "Уроков всего"),
                                                                ("late", "Не отмечено вовремя"), ("pct", "%")], rating)}}


# ---------- 4. group plan ----------
async def _plan(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    t_now = now()
    gs = [g for g in groups if g.level_id]
    levels = {lv.id: lv for lv in await db.scalars(select(Level).where(Level.id.in_({g.level_id for g in gs})))} if gs else {}
    plans = {lid: plan.numbered(await plan.items(db, lid)) for lid in levels}
    names = await _names(db, {g.teacher_id for g in gs})
    lessons: dict[int, list[Lesson]] = {}
    if gs:
        for x in await db.scalars(select(Lesson).where(
                Lesson.group_id.in_([g.id for g in gs]), Lesson.status != LessonStatus.CANCELLED,
                Lesson.is_support.is_(False), Lesson.is_trial.is_(False)).order_by(Lesson.starts_at, Lesson.id)):
            lessons.setdefault(x.group_id, []).append(x)
    per_week = {}
    if gs:
        for gid, wd in (await db.execute(select(ScheduleRule.group_id, ScheduleRule.weekdays).where(
                ScheduleRule.group_id.in_([g.id for g in gs]), ScheduleRule.archived_at.is_(None),
                or_(ScheduleRule.valid_to.is_(None), ScheduleRule.valid_to >= c.today)))).all():
            per_week[gid] = per_week.get(gid, 0) + len(wd or [])
    out, counts = [], {"ok": 0, "late": 0, "far": 0, "ahead": 0, "nodata": 0}
    for g in gs:
        rows = plans.get(g.level_id) or []
        if not rows:
            continue
        by_id = {r["id"]: r for r in rows}
        mine = [x for x in lessons.get(g.id, []) if x.level_id == g.level_id]
        past = [x for x in mine if x.starts_at <= t_now]
        picked = [(i, by_id[x.plan_item_id]["no"]) for i, x in enumerate(past) if x.plan_item_id in by_id]
        base = {"_id": g.id, "_link": f"/groups/{g.id}", "group": g.name, "teacher": names.get(g.teacher_id),
                "level": levels[g.level_id].name, "start": _d(g.starts_on)}
        if not picked:
            counts["nodata"] += 1
            out.append({**base, "plan": None, "fact": None, "diff": None, "status": "Нет отметок тем", "end": None, "_k": "nodata"})
            continue
        i0, no0 = picked[0]
        plan_no = min(len(rows), no0 + (len(past) - 1 - i0))
        fact_no = picked[-1][1]
        diff = fact_no - plan_no
        k = ("far" if diff <= -th["plan_far"] else "late" if diff <= -th["plan_late"]
             else "ahead" if diff >= th["plan_ahead"] else "ok")
        counts[k] += 1
        left = max(0, len(rows) - fact_no)
        future = [x for x in mine if x.starts_at > t_now]
        if left == 0:
            end = None
        elif len(future) >= left:
            end = local(future[left - 1].starts_at).date()
        else:
            last = local(future[-1].starts_at).date() if future else c.today
            end = last + timedelta(days=math.ceil((left - len(future)) / max(1, per_week.get(g.id) or 3) * 7))
        label = {"ok": "По плану", "late": "Отстаёт", "far": "Сильно отстаёт", "ahead": "Опережает"}[k]
        out.append({**base, "plan": f"{plan_no}. {by_id_no(rows, plan_no)}", "fact": f"{fact_no}. {by_id_no(rows, fact_no)}",
                    "diff": diff, "status": label, "end": _d(end), "_red": k == "far", "_yellow": k == "late", "_k": k})
    order = {"far": 0, "late": 1, "nodata": 2, "ahead": 3, "ok": 4}
    out.sort(key=lambda r: (order[r["_k"]], r["diff"] if r["diff"] is not None else 0, r["group"]))
    cols = [("group", "Группа"), ("teacher", "Учитель"), ("level", "Уровень"), ("start", "Дата старта"), ("plan", "План на сегодня"),
            ("fact", "Факт"), ("diff", "Расхождение, уроков"), ("status", "Статус"), ("end", "Плановая дата окончания")]
    lists = {"plan_all": _list("План групп", cols, out)}
    for k, t in (("late", "Отстают"), ("far", "Сильно отстают"), ("ahead", "Опережают"), ("ok", "По плану"), ("nodata", "Нет отметок тем")):
        lists[f"plan_{k}"] = _list(f"План групп: {t.lower()}", cols, [r for r in out if r["_k"] == k])
    return {**counts, "lists": lists}


def by_id_no(rows: list[dict], no: int) -> str:
    t = rows[no - 1]["title"] if 0 < no <= len(rows) else ""
    return t if len(t) <= 60 else t[:58].rstrip() + "…"


# ---------- 5. tests ----------
async def _tests(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    t_now = now()
    gmap = {g.id: g for g in groups}
    soon_end = local_range(c.today, c.today + timedelta(days=th["tests_days"]))[1]
    out_soon, out_missing = [], []
    if not gmap:
        return {"soon": 0, "not_loaded": 0, "missing": 0, "lists": {}}
    ahead = list(await db.scalars(select(Lesson).where(
        Lesson.group_id.in_(gmap), Lesson.status != LessonStatus.CANCELLED, Lesson.is_support.is_(False),
        Lesson.is_trial.is_(False), Lesson.starts_at >= t_now - timedelta(hours=2), Lesson.starts_at < soon_end).order_by(Lesson.starts_at)))
    back_from = max(c.start, t_now - timedelta(days=60))
    behind = list(await db.scalars(select(Lesson).where(
        Lesson.group_id.in_(gmap), Lesson.status != LessonStatus.CANCELLED, Lesson.is_support.is_(False),
        Lesson.is_trial.is_(False), Lesson.starts_at >= back_from,
        Lesson.ends_at <= t_now - timedelta(days=th["results_days"])).order_by(Lesson.starts_at)))
    days = await plan.test_day(db, ahead + behind)
    lids = list(days)
    sessions = {}
    if lids:
        for lid, st, sid in (await db.execute(select(TestSession.lesson_id, TestSession.status, TestSession.id)
                                              .where(TestSession.lesson_id.in_(lids)))).all():
            sessions[lid] = (st, sid)
    open_by_group = set(await db.scalars(select(TestSession.group_id).where(
        TestSession.group_id.in_(gmap), TestSession.lesson_id.is_(None), TestSession.status != "finished")))
    members = dict((await db.execute(select(GroupMember.group_id, func.count()).where(
        GroupMember.group_id.in_(gmap), GroupMember.left_on.is_(None)).group_by(GroupMember.group_id))).all())
    names = await _names(db, {g.teacher_id for g in groups})
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    levels = dict((await db.execute(select(Level.id, Level.name))).all())
    forecast = await plan.forecast(db, ahead)
    for x in ahead:
        if x.id not in days:
            continue
        g = gmap[x.group_id]
        loaded = x.id in sessions or g.id in open_by_group
        row = forecast.get(x.id, ({}, False))[0]
        out_soon.append({"_id": x.id, "_link": f"/groups/{g.id}", "_red": not loaded, "date": _d(x.starts_at), "kind": days[x.id],
                         "group": g.name, "teacher": names.get(g.teacher_id), "branch": branches.get(g.branch_id),
                         "level": " · ".join(v for v in (levels.get(x.level_id), row.get("title")) if v),
                         "members": members.get(g.id, 0), "loaded": "Да" if loaded else "Нет"})
    # results: a finished session of the lesson, or old-style scores typed in for its students around that day
    old = {}
    behind_ids = [x.id for x in behind if x.id in days]
    if behind_ids:
        gids = {x.group_id for x in behind}
        for gid, d in (await db.execute(select(GroupMember.group_id, OldTestScore.taken_on).join(
                OldTestScore, OldTestScore.student_id == GroupMember.student_id).where(
                GroupMember.group_id.in_(gids), OldTestScore.archived_at.is_(None)))).all():
            old.setdefault(gid, set()).add(d)
    for x in behind:
        if x.id not in days:
            continue
        st = sessions.get(x.id)
        if st and st[0] == "finished":
            continue
        d = local(x.starts_at).date()
        if any(abs((o - d).days) <= 3 for o in old.get(x.group_id, ())):
            continue
        g = gmap[x.group_id]
        out_missing.append({"_id": x.id, "_link": f"/tests/sessions/{st[1]}" if st else f"/groups/{g.id}", "_red": True,
                            "date": _d(x.starts_at), "kind": days[x.id], "group": g.name, "teacher": names.get(g.teacher_id),
                            "branch": branches.get(g.branch_id), "days": (c.today - d).days})
    not_loaded = sum(1 for r in out_soon if r["_red"])
    return {"soon": len(out_soon), "not_loaded": not_loaded, "missing": len(out_missing), "lists": {
        "tests_soon": _list(f"Тесты в ближайшие {th['tests_days']} дня", [
            ("date", "Дата теста"), ("kind", "Тип теста"), ("group", "Группа"), ("teacher", "Учитель"), ("branch", "Филиал"),
            ("level", "Уровень, урок"), ("members", "Учеников"), ("loaded", "Тест загружен")], out_soon),
        "tests_missing": _list("Тест прошёл, результатов нет", [
            ("date", "Дата теста"), ("kind", "Тип теста"), ("group", "Группа"), ("teacher", "Учитель"), ("branch", "Филиал"),
            ("days", "Дней прошло")], out_missing)}}


# ---------- 6. below the threshold ----------
async def _low(db, c: Ctx, groups: list[Group]) -> dict:
    gmap = {g.id: g for g in groups}
    names = await _names(db, {g.teacher_id for g in groups})
    items: list[dict] = []
    tested: dict[int, list[int]] = {}  # group → [total, low]
    if gmap:
        q = (select(Attempt, Test, TestSession.group_id).join(TestSession, TestSession.id == Attempt.session_id)
             .join(Test, Test.id == Attempt.test_id)
             .where(TestSession.group_id.in_(gmap), Test.kind.in_(THRESHOLDS), Attempt.status == "done",
                    Attempt.student_id.is_not(None), Attempt.voided_at.is_(None), Attempt.trial.is_(False),
                    Attempt.finished_at >= c.start, Attempt.finished_at < c.end))
        rows = (await db.execute(q.order_by(Attempt.finished_at))).all()
        tops: dict[int, int] = {}
        from app.models import Question

        for tid in {t.id for _, t, _ in rows}:
            tops[tid] = await db.scalar(select(func.coalesce(func.sum(Question.points), 0)).where(
                Question.test_id == tid, Question.archived_at.is_(None))) or 0
        tries: dict[tuple[int, int], int] = {}
        for a, t, gid in rows:
            key = (a.student_id, t.id)
            tries[key] = tries.get(key, 0) + 1
            top = tops.get(t.id) or t.max_score or 100
            pct = round(100 * a.score / top, 1) if top else 0
            lim = THRESHOLDS[t.kind]
            stat = tested.setdefault(gid, [0, 0])
            stat[0] += 1
            if pct < lim:
                stat[1] += 1
                items.append({"ref": f"a:{a.id}", "sid": a.student_id, "gid": gid, "kind": "Финал-тест" if t.kind == "final" else "Прогресс-тест",
                              "title": t.title, "date": a.finished_at, "pct": pct, "lim": lim, "try": tries[key]})
        member_of = dict((await db.execute(select(GroupMember.student_id, GroupMember.group_id).where(
            GroupMember.group_id.in_(gmap), GroupMember.left_on.is_(None)))).all())
        for o in await db.scalars(select(OldTestScore).where(
                OldTestScore.student_id.in_(list(member_of)), OldTestScore.archived_at.is_(None),
                OldTestScore.taken_on >= c.date_from, OldTestScore.taken_on <= c.date_to)):
            lim = THRESHOLDS.get(o.kind)
            if not lim:
                continue
            pct = round(100 * o.score / o.max_score, 1) if o.max_score else 0
            gid = member_of[o.student_id]
            stat = tested.setdefault(gid, [0, 0])
            stat[0] += 1
            if pct < lim:
                stat[1] += 1
                items.append({"ref": f"o:{o.id}", "sid": o.student_id, "gid": gid, "kind": "Финал-тест" if o.kind == "final" else "Прогресс-тест",
                              "title": o.title, "date": o.taken_on, "pct": pct, "lim": lim, "try": 1})
    sids = {i["sid"] for i in items}
    snames = dict((await db.execute(select(Student.id, Student.full_name).where(Student.id.in_(sids)))).all()) if sids else {}
    marks = {(m.student_id, m.ref): m for m in await db.scalars(select(MethodistMark).where(
        MethodistMark.kind == "low", MethodistMark.student_id.in_(sids)))} if sids else {}
    open_rows, closed_rows = [], []
    for i in items:
        m = marks.get((i["sid"], i["ref"]))
        g = gmap[i["gid"]]
        st = m.status if m else "new"
        r = {"_id": i["sid"], "_link": f"/students/{i['sid']}", "_ref": i["ref"], "_red": st == "new",
             "_mark": {"decision": m.decision if m else None, "due_on": m.due_on.isoformat() if m and m.due_on else None,
                       "status": st, "comment": m.comment if m else None},
             "name": snames.get(i["sid"]), "group": f"{g.name}, {names.get(g.teacher_id) or ''}".strip(", "),
             "test": f"{i['kind']} · {i['title']}, {_d(i['date'])}", "score": f"{i['pct']:g}% / {i['lim']}%", "try": i["try"],
             "decision": DECISIONS.get(m.decision) if m and m.decision else None, "due": _d(m.due_on) if m else None,
             "status": MARK_STATUSES[st]}
        (closed_rows if st == "closed" else open_rows).append(r)
    cols = [("name", "Ученик"), ("group", "Группа, учитель"), ("test", "Тест, дата"), ("score", "Балл / порог"), ("try", "Попытка"),
            ("decision", "Решение методиста"), ("due", "Срок решения"), ("status", "Статус")]
    by_group = [{"group": gmap[gid].name, "teacher": names.get(gmap[gid].teacher_id), "tested": v[0], "low": v[1],
                 "pct": f"{round(100 * v[1] / v[0])}%" if v[0] else "—", "_red": v[1] > 0}
                for gid, v in sorted(tested.items(), key=lambda kv: -(kv[1][1] / kv[1][0] if kv[1][0] else 0))]
    no_decision = sum(1 for r in open_rows if r["_mark"]["decision"] is None)
    return {"open": len(open_rows), "no_decision": no_decision, "lists": {
        "low_open": _list("Ниже порогового балла", cols, open_rows),
        "low_new": _list("Ниже порога, без решения", cols, [r for r in open_rows if r["_mark"]["decision"] is None]),
        "low_closed": _list("Ниже порога: закрытые", cols, closed_rows),
        "low_groups": _list("Итог по группам", [("group", "Группа"), ("teacher", "Учитель"), ("tested", "Сдавали"),
                                               ("low", "Ниже порога"), ("pct", "%")], by_group)}}


# ---------- 7. absences ----------
async def _absences(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    first, last = _month(c.date_to)
    m_start, m_end = local_range(first, last)
    month = first.strftime("%Y-%m")
    q = (select(Attendance.student_id, Attendance.status, Lesson.group_id, Lesson.starts_at).join(Lesson, Lesson.id == Attendance.lesson_id)
         .where(Attendance.student_id.is_not(None), Lesson.starts_at >= m_start, Lesson.starts_at < m_end,
                _lesson_scope(c, groups), Lesson.status != LessonStatus.CANCELLED))
    per: dict[int, dict] = {}
    for sid, status, gid, at in (await db.execute(q.order_by(Lesson.starts_at))).all():
        p = per.setdefault(sid, {"abs": 0, "exc": 0, "gid": None})
        if status in ("absent", "excused"):
            p["abs"] += 1
            p["exc"] += int(status == "excused")
        p["gid"] = gid or p["gid"]
    sids = [sid for sid, p in per.items() if p["abs"] > th["absence_limit"]]
    studs = {s.id: s for s in await db.scalars(select(Student).where(Student.id.in_(sids), Student.archived_at.is_(None),
                                                                     c.branch_ok(Student.branch_id)))} if sids else {}
    sids = list(studs)
    streak, last_visit, stopped = {}, {}, set()
    if sids:
        for sid, status, at in (await db.execute(
                select(Attendance.student_id, Attendance.status, Lesson.starts_at).join(Lesson, Lesson.id == Attendance.lesson_id)
                .where(Attendance.student_id.in_(sids), Lesson.starts_at >= now() - timedelta(days=120), Lesson.starts_at <= now())
                .order_by(Lesson.starts_at.desc()))).all():
            if status in ("present", "late"):
                last_visit.setdefault(sid, at)
                stopped.add(sid)
            elif sid not in stopped and status in ("absent", "excused"):
                streak[sid] = streak.get(sid, 0) + 1
    graw = {gid: (name, tid) for gid, name, tid in (await db.execute(select(Group.id, Group.name, Group.teacher_id).where(
        Group.id.in_({per[s]["gid"] for s in sids if per[s]["gid"]})))).all()} if sids else {}
    names = await _names(db, {t for _, t in graw.values()})
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    phones = await _parent_phones(db, c, sids)
    marks = {m.student_id: m for m in await db.scalars(select(MethodistMark).where(
        MethodistMark.kind == "absence", MethodistMark.ref == month, MethodistMark.student_id.in_(sids)))} if sids else {}
    rows = []
    for sid in sids:
        s, p = studs[sid], per[sid]
        g = graw.get(p["gid"])
        m = marks.get(sid)
        contacted = bool(m and m.status == "closed")
        k = streak.get(sid, 0)
        rows.append({"_id": sid, "_link": f"/students/{sid}", "_ref": month, "_red": k >= 3,
                     "_mark": {"contacted": contacted, "comment": m.comment if m else None},
                     "name": s.full_name, "group": f"{g[0]}, {names.get(g[1]) or ''}".strip(", ") if g else None,
                     "branch": branches.get(s.branch_id), "count": p["abs"], "excused": p["exc"], "streak": k,
                     "last": _d(last_visit.get(sid)), "parent": phones.get(sid),
                     "contacted": (f"Да, {_d(m.updated_at)}" + (f": {m.comment}" if m.comment else "")) if contacted else "Нет",
                     "_open": not contacted})
    rows.sort(key=lambda r: (not r["_open"], -r["streak"], -r["count"]))
    cols = [("name", "Ученик"), ("group", "Группа, учитель"), ("branch", "Филиал"), ("count", "Пропусков за месяц"),
            ("excused", "Из них предупредил"), ("streak", "Пропусков подряд"), ("last", "Последний визит"),
            ("parent", "Телефон родителя"), ("contacted", "Связались")]
    not_contacted = [r for r in rows if r["_open"]]
    return {"count": len(rows), "not_contacted": len(not_contacted), "month": month, "lists": {
        "absences": _list(f"Пропусков больше {th['absence_limit']} за месяц", cols, rows),
        "absences_open": _list("Пропуски: не связались", cols, not_contacted)}}


# ---------- 8. parent feedback ----------
async def _feedback(db, c: Ctx, groups: list[Group], th: dict) -> dict:
    first, last = _month(c.date_to)
    pairs = []
    if groups:
        pairs = (await db.execute(select(Group.teacher_id, Group.name, Student).join(GroupMember, GroupMember.group_id == Group.id)
                                  .join(Student, Student.id == GroupMember.student_id)
                                  .where(Group.id.in_([g.id for g in groups]), GroupMember.left_on.is_(None),
                                         Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE))).all()
    on = min(last, c.today)
    no_age = set()
    due: dict[tuple[int, int], tuple[str, Student]] = {}
    for tid, gname, s in pairs:
        a = _age(s.birth_date, on)
        if a is None:
            no_age.add(s.id)
            continue
        if th["feedback_age_min"] <= a <= th["feedback_age_max"]:
            due.setdefault((tid, s.id), (gname, s))
    given = set((await db.execute(select(ParentFeedback.teacher_id, ParentFeedback.student_id).where(
        ParentFeedback.given_on >= first, ParentFeedback.given_on <= last))).all()) if due else set()
    names = await _names(db, {t for t, _ in due})
    phones = await _parent_phones(db, c, {sid for _, sid in due})
    red = c.today >= first.replace(day=min(28, th["feedback_red_day"])) and first <= c.today
    per: dict[int, dict] = {}
    missing = []
    for (tid, sid), (gname, s) in sorted(due.items(), key=lambda kv: (names.get(kv[0][0]) or "", kv[1][1].full_name)):
        p = per.setdefault(tid, {"teacher": names.get(tid), "students": 0, "given": 0})
        p["students"] += 1
        if (tid, sid) in given:
            p["given"] += 1
        else:
            missing.append({"_id": sid, "_link": f"/students/{sid}", "_red": red, "teacher": names.get(tid), "name": s.full_name,
                            "group": gname, "parent": phones.get(sid)})
    summary = []
    for p in sorted(per.values(), key=lambda p: (p["given"] / p["students"], p["teacher"] or "")):
        pct = round(100 * p["given"] / p["students"])
        summary.append({"teacher": p["teacher"], "students": p["students"], "given": p["given"], "missing": p["students"] - p["given"],
                        "pct": f"{pct}%", "_red": red and pct < 100})
    total = sum(p["students"] for p in per.values())
    done = sum(p["given"] for p in per.values())
    return {"total": total, "given": done, "pct": round(100 * done / total) if total else 100, "month": first.strftime("%Y-%m"),
            "no_age": len(no_age), "red": red, "lists": {
                "feedback_teachers": _list("Обратная связь родителям по учителям", [
                    ("teacher", "Учитель"), ("students", "Учеников"), ("given", "ОС дана"), ("missing", "Не дана"), ("pct", "%")], summary),
                "feedback_missing": _list("Обратная связь не дана", [
                    ("teacher", "Учитель"), ("name", "Ученик"), ("group", "Группа"), ("parent", "Родитель, телефон")], missing)}}


async def build(db, c: Ctx) -> dict:
    th = await thresholds(db)
    groups = await _groups(db, c)
    tasks = await _tasks(db, c)
    studs = await _students(db, c, groups, th)
    att = await _attendance(db, c, groups, th)
    pl = await _plan(db, c, groups, th)
    tests = await _tests(db, c, groups, th)
    low = await _low(db, c, groups)
    ab = await _absences(db, c, groups, th)
    fb = await _feedback(db, c, groups, th)
    fb_color = ("green" if fb["pct"] >= 100 else "red" if fb["red"] and fb["pct"] < 70 else "yellow")
    cards = [
        {"key": "tasks", "title": "Задачи учителей", "value": tasks["open"], "sub": f"просрочено {tasks['overdue']}",
         "color": _color(tasks["overdue"], 1, 3), "list": "tasks_overdue" if tasks["overdue"] else "tasks_open"},
        {"key": "attendance", "title": "Посещаемость не отмечена", "value": att["unmarked"], "sub": "уроков",
         "color": _color(att["unmarked"], 1, 3), "list": "att_unmarked"},
        {"key": "students", "title": "Ученики", "value": studs["total"],
         "sub": f"новых {studs['new']} · пауза {studs['frozen']} · ждут {studs['waiting']}",
         "color": "red" if studs["long_wait"] else "green", "list": "students_waiting" if studs["long_wait"] else "students_total"},
        {"key": "plan", "title": "План групп", "value": pl["late"] + pl["far"], "sub": f"отстают из {sum(v for k, v in pl.items() if k != 'lists')}",
         "color": "red" if pl["far"] else "yellow" if pl["late"] else "green",
         "list": "plan_far" if pl["far"] else "plan_late" if pl["late"] else "plan_all"},
        {"key": "tests", "title": f"Тесты через {th['tests_days']} дня", "value": tests["soon"],
         "sub": f"не загружено {tests['not_loaded']}" if tests["not_loaded"] else "групп",
         "color": "red" if tests["not_loaded"] else "yellow" if tests["soon"] else "green", "list": "tests_soon"},
        {"key": "low", "title": "Ниже порога", "value": low["no_decision"], "sub": "без решения",
         "color": "red" if low["no_decision"] else "green", "list": "low_new"},
        {"key": "absences", "title": f"Пропуски больше {th['absence_limit']}", "value": ab["not_contacted"], "sub": "не связались",
         "color": "red" if ab["not_contacted"] else "green", "list": "absences_open"},
        {"key": "feedback", "title": "Обратная связь родителям", "value": f"{fb['pct']}%", "sub": f"{fb['given']} из {fb['total']}",
         "color": fb_color, "list": "feedback_missing"},
    ]
    lists = {}
    for part in (tasks, studs, att, pl, tests, low, ab, fb):
        lists.update(part.pop("lists"))
    return {"period": {"from": c.date_from.isoformat(), "to": c.date_to.isoformat()}, "settings": th, "cards": cards,
            "tasks": tasks, "students": studs, "attendance": att, "plan": pl, "tests": tests, "low": low, "absences": ab,
            "feedback": fb, "lists": lists, "decisions": DECISIONS, "mark_statuses": MARK_STATUSES}


@router.get("/methodist/dashboard")
async def dashboard(db: DB, actor: Actor = require("methodist", "view"), branch_id: int | None = None,
                    date_from: date | None = Query(default=None, alias="from"), date_to: date | None = Query(default=None, alias="to"),
                    teacher_id: int | None = None, level_id: int | None = None, group_id: int | None = None) -> dict:
    out = await build(db, Ctx(actor, branch_id, date_from, date_to, teacher_id, level_id, group_id))
    out["can_edit"] = actor.can("methodist", "edit")
    return out


@router.get("/methodist/export")
async def export(db: DB, actor: Actor = require("methodist", "view"), list_key: str = Query(alias="list", max_length=40),
                 branch_id: int | None = None, date_from: date | None = Query(default=None, alias="from"),
                 date_to: date | None = Query(default=None, alias="to"), teacher_id: int | None = None,
                 level_id: int | None = None, group_id: int | None = None) -> StreamingResponse:
    data = await build(db, Ctx(actor, branch_id, date_from, date_to, teacher_id, level_id, group_id))
    lst = data["lists"].get(list_key)
    if lst is None:
        raise not_found("Список")
    return xlsx(lst, f"methodist-{list_key}.xlsx")


def xlsx(lst: dict, filename: str) -> StreamingResponse:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = lst["title"][:31].replace("/", "-").replace(":", "")
    ws.append([c["title"] for c in lst["cols"]])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="012169")
    for r in lst["rows"]:
        ws.append([r.get(c["key"]) for c in lst["cols"]])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
                cell.data_type = "s"
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(45, max(10, *(len(str(x.value or "")) + 2 for x in col)))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


class SettingsIn(In):
    attendance_hours: int = Field(ge=1, le=72)
    tests_days: int = Field(ge=1, le=14)
    results_days: int = Field(ge=1, le=14)
    absence_limit: int = Field(ge=1, le=20)
    plan_late: int = Field(ge=1, le=20)
    plan_far: int = Field(ge=2, le=40)
    plan_ahead: int = Field(ge=1, le=20)
    wait_days: int = Field(ge=1, le=90)
    feedback_red_day: int = Field(ge=1, le=28)
    feedback_age_min: int = Field(ge=3, le=30)
    feedback_age_max: int = Field(ge=3, le=30)


@router.put("/methodist/settings")
async def put_settings(body: SettingsIn, db: DB, actor: Actor = require("methodist", "edit")) -> dict:
    if body.plan_far <= body.plan_late:
        raise bad_request("«Сильно отстаёт» должно быть больше, чем «Отстаёт»")
    if body.feedback_age_min > body.feedback_age_max:
        raise bad_request("Возраст «от» больше, чем «до»")
    s = await db.scalar(select(Setting).where(Setting.key == SETTING))
    before = s.value if s else None
    if s is None:
        s = Setting(key=SETTING, value={"v": {}})
        db.add(s)
    s.value, s.updated_by = {"v": body.model_dump()}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="methodist.settings", entity="setting", entity_id=s.id, ip=actor.ip,
                      before=before, after=s.value)
    await db.commit()
    return await thresholds(db)


class MarkIn(In):
    kind: str = Field(pattern="^(absence|low)$")
    student_id: int
    ref: str = Field(pattern=r"^(\d{4}-\d{2}|[ao]:\d{1,12})$")
    contacted: bool | None = None  # absence
    decision: str | None = Field(default=None, pattern="^(retake|support|repeat|transfer)$")  # low
    due_on: date | None = None
    status: str | None = Field(default=None, pattern="^(new|work|closed)$")
    comment: str | None = Field(default=None, max_length=1000)


@router.put("/methodist/marks")
async def put_mark(body: MarkIn, db: DB, actor: Actor = require("methodist", "edit")) -> dict:
    s = await db.get(Student, body.student_id)
    allowed = actor.branches_for("methodist", "edit")
    if s is None or (allowed is not None and s.branch_id not in allowed):
        raise not_found("Ученик")
    if (body.kind == "absence") != (body.ref[:1].isdigit()):
        raise bad_request("Не тот вид отметки")
    if body.kind == "low":
        kind, rid = body.ref.split(":")
        ok = (await db.scalar(select(Attempt.id).where(Attempt.id == int(rid), Attempt.student_id == s.id)) if kind == "a"
              else await db.scalar(select(OldTestScore.id).where(OldTestScore.id == int(rid), OldTestScore.student_id == s.id)))
        if not ok:
            raise not_found("Результат теста")
    m = await db.scalar(select(MethodistMark).where(MethodistMark.kind == body.kind, MethodistMark.student_id == s.id,
                                                    MethodistMark.ref == body.ref))
    if m is None:
        m = MethodistMark(kind=body.kind, student_id=s.id, ref=body.ref, status="new")
        db.add(m)
    before = {"status": m.status, "decision": m.decision}
    if body.kind == "absence":
        m.status = "closed" if body.contacted else "new"
    else:
        if body.status == "closed" and not (body.decision or m.decision):
            raise bad_request("Сначала выберите решение")
        m.decision = body.decision or m.decision
        m.due_on = body.due_on
        m.status = body.status or ("work" if m.decision else "new")
    m.comment = (body.comment or "").strip() or None
    m.updated_by = actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action=f"methodist.{body.kind}", entity="student", entity_id=s.id,
                      branch_id=s.branch_id, ip=actor.ip, before=before,
                      after={"ref": body.ref, "status": m.status, "decision": m.decision})
    await db.commit()
    return {"status": m.status, "decision": m.decision, "due_on": m.due_on, "comment": m.comment}


# ---------- parent feedback in the student's card ----------
class FeedbackIn(In):
    given_on: date
    method: str = Field(pattern="^(call|whatsapp|meeting)$")
    text: str = Field(min_length=3, max_length=2000)


def _fb_out(f: ParentFeedback, names: dict) -> dict:
    return {"id": f.id, "given_on": f.given_on, "method": f.method, "method_title": METHODS[f.method], "text": f.text,
            "teacher": names.get(f.teacher_id), "teacher_id": f.teacher_id}


@router.get("/students/{student_id}/parent-feedback")
async def list_feedback(student_id: int, db: DB, actor: Actor = require("students", "view")) -> dict:
    s = await get_student_scoped(db, actor, student_id)
    rows = list(await db.scalars(select(ParentFeedback).where(ParentFeedback.student_id == s.id)
                                 .order_by(ParentFeedback.given_on.desc(), ParentFeedback.id.desc()).limit(100)))
    names = await _names(db, {f.teacher_id for f in rows})
    return {"items": [_fb_out(f, names) for f in rows], "can_add": await _may_give(db, actor, s.id)}


async def _may_give(db, actor: Actor, student_id: int) -> bool:
    """The student's teacher (an open membership in his group), the methodist, or who edits students."""
    if actor.can("methodist", "edit") or actor.can("students", "edit"):
        return True
    return bool(await db.scalar(select(GroupMember.id).join(Group, Group.id == GroupMember.group_id).where(
        GroupMember.student_id == student_id, GroupMember.left_on.is_(None), Group.teacher_id == actor.id).limit(1)))


@router.post("/students/{student_id}/parent-feedback", status_code=201)
async def add_feedback(student_id: int, body: FeedbackIn, db: DB, actor: Actor = require("students", "view")) -> dict:
    s = await get_student_scoped(db, actor, student_id)
    if not await _may_give(db, actor, s.id):
        raise forbidden("Обратную связь пишет учитель ученика")
    if body.given_on > today() or body.given_on < today() - timedelta(days=45):
        raise bad_request("Дата: не позже сегодня и не раньше 45 дней назад")
    teacher = actor.id
    if not await db.scalar(select(Group.id).join(GroupMember, GroupMember.group_id == Group.id).where(
            GroupMember.student_id == s.id, GroupMember.left_on.is_(None), Group.teacher_id == actor.id).limit(1)):
        # a methodist or an admin writes it for the student's teacher
        own = await _student_groups(db, [s.id])
        teacher = own[s.id][2] if s.id in own else actor.id
    f = ParentFeedback(student_id=s.id, teacher_id=teacher, given_on=body.given_on, method=body.method, text=body.text.strip())
    db.add(f)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="student.parent_feedback", entity="student", entity_id=s.id,
                      branch_id=s.branch_id, ip=actor.ip, after={"given_on": body.given_on.isoformat(), "method": body.method})
    await db.commit()
    return _fb_out(f, await _names(db, {teacher}))


# ---------- notifications ----------
class _JobActor:
    """The morning summary counts over the whole school; it carries no phones."""

    def branches_for(self, module, action):
        return None

    def can(self, module, action):
        return False


async def morning(db) -> int:
    """9:00 school time: the methodists get a short summary of their dashboard."""
    from app.models import Role as R
    from app.services.messaging import notify_user

    sent = 0
    for uid in await retention.methodists(db, None):
        if not await db.scalar(select(UserRole.id).join(R, R.id == UserRole.role_id).where(
                UserRole.user_id == uid, func.lower(R.name).like("%методист%"))):
            continue  # no methodist in the school: the owner gets nothing
        actor = _JobActor()
        d = await build(db, Ctx(actor, None, None, None, None, None, None))
        parts = [f"просроченных задач {d['tasks']['overdue']}", f"неотмеченных уроков {d['attendance']['unmarked']}",
                 f"тестов на {d['settings']['tests_days']} дня {d['tests']['soon']}", f"ниже порога без решения {d['low']['no_decision']}",
                 f"пропуски без связи {d['absences']['not_contacted']}"]
        await notify_user(db, uid, "task", "Дашборд методиста на сегодня", body=", ".join(parts), link="/dashboard?tab=methodist")
        sent += 1
    return sent


async def teacher_reminders(db) -> int:
    """A task of a teacher is due tomorrow; on the 20th, the students still without parent feedback this month."""
    from app.jobs import once
    from app.services.messaging import notify_user

    sent = 0
    t_now = now()
    for t, uid in (await db.execute(select(Task, TaskAssignee.user_id).join(TaskAssignee, TaskAssignee.task_id == Task.id).where(
            Task.archived_at.is_(None), Task.auto_kind.is_(None), Task.status.in_((TaskStatus.NEW, TaskStatus.IN_PROGRESS)),
            Task.due_at > t_now + timedelta(hours=23), Task.due_at <= t_now + timedelta(hours=24)))).all():
        if await once(f"task-tomorrow:{t.id}:{uid}"):
            await notify_user(db, uid, "task", f"Завтра срок задачи: {t.title}", link=f"/tasks/{t.id}")
            sent += 1
    d = today()
    if d.day == 20 and local(t_now).hour >= 10 and await once(f"feedback-20:{d}", 3 * 86400):
        th = await thresholds(db)
        first, last = _month(d)
        given = set((await db.execute(select(ParentFeedback.teacher_id, ParentFeedback.student_id).where(
            ParentFeedback.given_on >= first, ParentFeedback.given_on <= last))).all())
        todo: dict[int, list[str]] = {}
        for tid, s in (await db.execute(select(Group.teacher_id, Student).join(GroupMember, GroupMember.group_id == Group.id)
                                        .join(Student, Student.id == GroupMember.student_id).where(
                Group.archived_at.is_(None), Group.status != "finished", Group.kind.in_(TEACHING), GroupMember.left_on.is_(None),
                Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE))).all():
            a = _age(s.birth_date, d)
            if a is not None and th["feedback_age_min"] <= a <= th["feedback_age_max"] and (tid, s.id) not in given:
                todo.setdefault(tid, []).append(s.full_name)
        for tid, names in todo.items():
            await notify_user(db, tid, "task", f"Обратная связь родителям: осталось {len(names)}",
                              body=", ".join(sorted(set(names)))[:500], link="/students")
            sent += 1
    return sent
