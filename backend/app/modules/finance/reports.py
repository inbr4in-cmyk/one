"""«Отчёты» (owner, 27.11.2026): the work of managers and of teachers over any days, for administrators.

Managers: a lead belongs to its responsible manager (or, with none, to who brought it in) — the same rule as the CRM
analytics. What happened in the period is counted by the day it happened (a stage move, a note, a payment)."""
from datetime import date, timedelta

from fastapi import APIRouter
from sqlalchemy import func, or_, select

from app.core.deps import DB, Actor, require
from app.models import Accrual, Attendance, Group, Lead, LeadEvent, LeadStage, Lesson, Payment, Pipeline, PlanItem, Task, TaskAssignee, User
from app.models.learning import AttendanceStatus, LessonStatus
from app.models.work import TaskStatus
from app.modules.finance.router import _branches, _xlsx
from app.services import crm
from app.services.clock import local_range, now, today

router = APIRouter(tags=["reports"])

# Administrators only (the owner and branch administrators hold students.archive), each inside his branches.
ADMIN = ("students", "archive")


def _days(date_from: date | None, date_to: date | None):
    d2 = date_to or today()
    d1 = date_from or d2.replace(day=1)
    if d1 > d2:
        d1, d2 = d2, d1
    if d2 - d1 > timedelta(days=366):
        d1 = d2 - timedelta(days=366)
    return d1, d2, *local_range(d1, d2)


def _pct(a: int, b: int) -> int | None:
    return round(100 * a / b) if b else None


async def _names(db, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}


MANAGER_COLS = [("new", "Новые лиды"), ("worked", "Отработано лидов"), ("actions", "Звонки и заметки"),
                ("trial_booked", "Записал на пробный"), ("trial_done", "Пришли на пробный"), ("paid", "Оплатили"),
                ("returned", "Вернулись (старые ученики)"), ("lost", "Отказы"), ("conversion", "Конверсия, %"),
                ("tasks_done", "Задач выполнено"), ("tasks_overdue", "Просрочено задач"), ("sales", "Продаж"),
                ("sales_sum", "Сумма продаж, тг"), ("bonus", "Бонусы, тг")]


async def managers_data(db, actor: Actor, date_from, date_to, branch_id, manager_id) -> dict:
    d1, d2, start, end = _days(date_from, date_to)
    branches = _branches(actor, *ADMIN, branch_id)

    def br(col):
        return or_(col.in_(branches), col.is_(None)) if branches is not None else True

    rows: dict[int, dict] = {}

    def row(uid):
        return rows.setdefault(uid, {k: 0 for k, _ in MANAGER_COLS})

    who = func.coalesce(Lead.assignee_id, Lead.owner_id)
    main = await db.scalar(select(Pipeline.id).where(Pipeline.code == "main"))
    for uid, n in await db.execute(select(who, func.count()).where(br(Lead.branch_id), Lead.pipeline_id == main, Lead.created_at >= start,
                                                                   Lead.created_at < end).group_by(who)):
        if uid:
            row(uid)["new"] = n
    # what the manager did himself: notes, calls, meetings he wrote
    for uid, leads, n in await db.execute(
            select(LeadEvent.actor_id, func.count(func.distinct(LeadEvent.lead_id)), func.count())
            .join(Lead, Lead.id == LeadEvent.lead_id)
            .where(br(Lead.branch_id), crm.not_return(), crm.manual_event(), LeadEvent.at >= start, LeadEvent.at < end).group_by(LeadEvent.actor_id)):
        if uid:
            row(uid)["worked"], row(uid)["actions"] = leads, n
    # stage moves of the period go to the lead's manager; a lead moved twice to the same stage counts once
    stages = {s.id: s for s in await db.scalars(select(LeadStage))}
    pipes = dict((await db.execute(select(Pipeline.id, Pipeline.code))).all())
    seen = set()
    for lead_id, uid, meta in await db.execute(
            select(LeadEvent.lead_id, who, LeadEvent.meta).join(Lead, Lead.id == LeadEvent.lead_id)
            .where(br(Lead.branch_id), LeadEvent.kind == "stage", LeadEvent.at >= start, LeadEvent.at < end)):
        st = stages.get((meta or {}).get("to"))
        if not uid or st is None:
            continue
        pipe = pipes.get(st.pipeline_id)
        key = None
        if pipe == "main":
            key = "paid" if st.is_won else "lost" if st.is_lost else st.code if st.code in ("trial_booked", "trial_done") else None
        if key and (lead_id, key) not in seen:
            seen.add((lead_id, key))
            row(uid)[key] += 1
    lead_task = (Task.link_type == "lead", Task.archived_at.is_(None),
                 Task.link_id.not_in(select(Lead.id).join(Pipeline, Pipeline.id == Lead.pipeline_id).where(Pipeline.code == "return")))
    for uid, n in await db.execute(
            select(TaskAssignee.user_id, func.count()).join(Task, Task.id == TaskAssignee.task_id)
            .where(*lead_task, br(Task.branch_id), Task.status == TaskStatus.DONE, Task.done_at >= start, Task.done_at < end)
            .group_by(TaskAssignee.user_id)):
        row(uid)["tasks_done"] = n
    for uid, n in await db.execute(
            select(TaskAssignee.user_id, func.count()).join(Task, Task.id == TaskAssignee.task_id)
            .where(*lead_task, br(Task.branch_id), Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED)), Task.due_at < now())
            .group_by(TaskAssignee.user_id)):
        row(uid)["tasks_overdue"] = n
    seller = func.coalesce(Payment.seller_id, Payment.received_by)
    for uid, n, total in await db.execute(
            select(seller, func.count(), func.coalesce(func.sum(Payment.amount - Payment.refunded), 0))
            .where(br(Payment.branch_id), Payment.category == "course", Payment.paid_at >= start, Payment.paid_at < end).group_by(seller)):
        # a cashier who only takes money is not a manager: counted for those who also work leads
        if uid in rows:
            row(uid)["sales"], row(uid)["sales_sum"] = n, int(total)
    # Owner, 15.12.2026: a former student (left / finished) who came back and paid, to the one who sold it
    for uid, n in await db.execute(
            select(seller, func.count()).where(br(Payment.branch_id), Payment.category == "course", Payment.is_return.is_(True),
                                               Payment.paid_at >= start, Payment.paid_at < end).group_by(seller)):
        row(uid)["returned"] = n
    if rows:
        for uid, total in await db.execute(
                select(Accrual.user_id, func.coalesce(func.sum(Accrual.amount), 0))
                .where(Accrual.user_id.in_(rows), Accrual.kind.in_(("sale", "return", "trial_visit")),
                       Accrual.created_at >= start, Accrual.created_at < end).group_by(Accrual.user_id)):
            row(uid)["bonus"] = int(total)
    names = await _names(db, rows)
    out = []
    for uid, r in rows.items():
        r["conversion"] = _pct(r["paid"], r["new"])
        out.append({"user_id": uid, "name": names.get(uid) or "—", **r})
    out.sort(key=lambda r: (-r["new"], -r["worked"], r["name"]))
    people = [{"id": r["user_id"], "name": r["name"]} for r in sorted(out, key=lambda r: r["name"])]
    if manager_id:
        out = [r for r in out if r["user_id"] == manager_id]
    total = {k: sum(r[k] or 0 for r in out) for k, _ in MANAGER_COLS}
    total["conversion"] = _pct(total["paid"], total["new"])
    return {"period": [d1, d2], "rows": out, "total": total, "people": people}


TEACHER_COLS = [("planned", "Уроков по расписанию"), ("held", "Проведено"), ("held_pct", "Проведено, %"),
                ("not_marked", "Не отмечено"), ("cancelled", "Отменено"), ("subs", "Замены за других"),
                ("plan_pct", "По плану уровня, %"), ("attendance_pct", "Посещаемость, %"),
                ("pay_lessons", "За уроки, тг"), ("pay_other", "Бонусы, тг"), ("pay_total", "Итого, тг")]


async def teachers_data(db, actor: Actor, date_from, date_to, branch_id, teacher_id) -> dict:
    d1, d2, start, end = _days(date_from, date_to)
    branches = _branches(actor, *ADMIN, branch_id)
    br = Lesson.branch_id.in_(branches) if branches is not None else True
    teacher = func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id)
    in_days = (br, Lesson.starts_at >= start, Lesson.starts_at < end)
    planned_levels = set(await db.scalars(select(PlanItem.level_id).where(PlanItem.archived_at.is_(None)).distinct()))
    rows: dict[int, dict] = {}

    def row(uid):
        return rows.setdefault(uid, {**{k: 0 for k, _ in TEACHER_COLS}, "_plan_due": 0, "_plan": 0, "_came": 0, "_marks": 0})

    t = now()
    for x, kind in await db.execute(select(Lesson, Group.kind).outerjoin(Group, Group.id == Lesson.group_id).where(*in_days)):
        uid = x.actual_teacher_id or x.teacher_id
        if not uid:
            continue
        r = row(uid)
        if x.status == LessonStatus.CANCELLED:
            r["cancelled"] += 1
            continue
        r["planned"] += 1
        if x.actual_teacher_id and x.teacher_id and x.actual_teacher_id != x.teacher_id:
            r["subs"] += 1
        held = x.status == LessonStatus.DONE or x.attendance_marked_at is not None
        if held:
            r["held"] += 1
            # only an ordinary group goes by the level's plan lesson by lesson
            if kind == "group" and x.level_id in planned_levels and not x.is_support and not x.is_trial:
                r["_plan_due"] += 1
                r["_plan"] += x.plan_item_id is not None
        elif x.ends_at < t:
            r["not_marked"] += 1
    for uid, came, n in await db.execute(
            select(teacher, func.count().filter(Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE))), func.count())
            .join(Lesson, Lesson.id == Attendance.lesson_id)
            .where(*in_days, Attendance.student_id.is_not(None), Lesson.status != LessonStatus.CANCELLED).group_by(teacher)):
        if uid:
            row(uid)["_came"], row(uid)["_marks"] = came, n
    # pay for the lessons of these days (whenever it was counted), with later corrections of the same lessons
    for uid, total in await db.execute(
            select(Accrual.user_id, func.coalesce(func.sum(Accrual.amount), 0)).join(Lesson, Lesson.id == Accrual.ref_id)
            .where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", *in_days).group_by(Accrual.user_id)):
        row(uid)["pay_lessons"] = int(total)
    ids = {f"lesson:{i}": i for i in await db.scalars(select(Lesson.id).where(*in_days))}
    if ids:
        for uid, total in await db.execute(
                select(Accrual.user_id, func.coalesce(func.sum(Accrual.amount), 0))
                .where(Accrual.kind == "correction", Accrual.ref_type.in_(ids)).group_by(Accrual.user_id)):
            row(uid)["pay_lessons"] += int(total)
    if rows:
        for uid, total in await db.execute(
                select(Accrual.user_id, func.coalesce(func.sum(Accrual.amount), 0))
                .where(Accrual.user_id.in_(rows), Accrual.kind.in_(("trial_retention", "final_test", "bonus", "deduction")),
                       Accrual.created_at >= start, Accrual.created_at < end).group_by(Accrual.user_id)):
            row(uid)["pay_other"] = int(total)
    names = await _names(db, rows)
    out = []
    for uid, r in rows.items():
        r["held_pct"] = _pct(r["held"], r["planned"])
        r["plan_pct"] = _pct(r.pop("_plan"), r.pop("_plan_due"))
        r["attendance_pct"] = _pct(r.pop("_came"), r.pop("_marks"))
        r["pay_total"] = r["pay_lessons"] + r["pay_other"]
        out.append({"user_id": uid, "name": names.get(uid) or "—", **r})
    out.sort(key=lambda r: r["name"])
    people = [{"id": r["user_id"], "name": r["name"]} for r in out]
    if teacher_id:
        out = [r for r in out if r["user_id"] == teacher_id]
    sums = ("planned", "held", "not_marked", "cancelled", "subs", "pay_lessons", "pay_other", "pay_total")
    total = {k: sum(r[k] for r in out) for k in sums}
    total["held_pct"] = _pct(total["held"], total["planned"])
    return {"period": [d1, d2], "rows": out, "total": total, "people": people}


@router.get("/reports/managers")
async def managers(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                   branch_id: int | None = None, manager_id: int | None = None) -> dict:
    return await managers_data(db, actor, date_from, date_to, branch_id, manager_id)


@router.get("/reports/teachers")
async def teachers(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                   branch_id: int | None = None, teacher_id: int | None = None) -> dict:
    return await teachers_data(db, actor, date_from, date_to, branch_id, teacher_id)


STATUS_RU = {"lead": "Лид", "trial": "Пробный", "active": "Учится", "waiting": "Ждёт группу", "frozen": "На паузе",
             "finished": "Закончил", "left": "Ушёл"}


async def student_states(db, studs: dict) -> dict[int, dict]:
    """Owner, 12.12.2026: the student's status now and since when. «Ушёл» = the leave day; «На паузе» = the running
    freeze (from–to); any other status = the day it was last set by hand (audit log), unknown for old cards."""
    from app.models import AuditLog, Freeze
    from app.models.learning import StudentStatus
    from app.services.clock import local

    out: dict[int, dict] = {}
    if not studs:
        return out
    ids = list(studs)
    set_on: dict[int, date] = {}
    for sid, at in await db.execute(select(AuditLog.entity_id, AuditLog.at).where(
            AuditLog.entity == "student", AuditLog.entity_id.in_(ids), AuditLog.action.in_(("student.update", "student.leave_decision")),
            AuditLog.after.has_key("status")).order_by(AuditLog.id)):
        set_on[sid] = local(at).date()
    d = today()
    frz: dict[int, tuple[date, date]] = {}
    for f in await db.scalars(select(Freeze).where(Freeze.student_id.in_(ids), Freeze.starts_on <= d, Freeze.ends_on >= d,
                                                   Freeze.ended_early_on.is_(None)).order_by(Freeze.id)):
        frz[f.student_id] = (f.starts_on, f.ends_on)
    for sid, s in studs.items():
        since = until = None
        if s.status == StudentStatus.LEFT and s.left_at:
            since = local(s.left_at).date()
        elif s.status == StudentStatus.FROZEN and sid in frz:
            since, until = frz[sid]
        else:
            since = set_on.get(sid)
        out[sid] = {"status": s.status, "status_since": since.isoformat() if since else None,
                    "status_until": until.isoformat() if until else None}
    return out


def status_text(r: dict) -> str:
    t = STATUS_RU.get(r.get("status"), r.get("status") or "")
    if r.get("status_since"):
        t += " с " + date.fromisoformat(r["status_since"]).strftime("%d.%m.%Y")
    if r.get("status_until"):
        t += " по " + date.fromisoformat(r["status_until"]).strftime("%d.%m.%Y")
    return t


async def tasks_data(db, actor: Actor, date_from, date_to, branch_id) -> dict:
    """Owner, 04.12.2026: the follow-up tasks of the period by kind. «Хочет уйти»: who was reported as leaving or left
    (when he left, why, who was responsible). «Пропускал урок»: who had a task about missed lessons (how many lessons
    he missed in these days, the reason written when the task was closed, who was responsible)."""
    from app.models import AuditLog, Student, TaskComment
    from app.models.learning import StudentStatus
    from app.services.clock import local

    d1, d2, start, end = _days(date_from, date_to)
    branches = _branches(actor, *ADMIN, branch_id)
    in_branch = Student.branch_id.in_(branches) if branches is not None else True

    async def tasks_of(kinds) -> dict[int, list[Task]]:
        out: dict[int, list[Task]] = {}
        for t in await db.scalars(select(Task).join(Student, Student.id == Task.link_id).where(
                Task.link_type == "student", Task.auto_kind.in_(kinds), Task.archived_at.is_(None), in_branch,
                Task.created_at >= start, Task.created_at < end).order_by(Task.id)):
            out.setdefault(t.link_id, []).append(t)
        return out

    async def people_of(task_ids) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        if task_ids:
            for tid, uid in await db.execute(select(TaskAssignee.task_id, TaskAssignee.user_id).where(TaskAssignee.task_id.in_(task_ids))):
                out.setdefault(tid, []).append(uid)
        return out

    async def results_of(task_ids) -> dict[int, str]:
        """What was written when the task was closed (its last «Результат: …»)."""
        out: dict[int, str] = {}
        if task_ids:
            for tid, text in await db.execute(select(TaskComment.task_id, TaskComment.text).where(
                    TaskComment.task_id.in_(task_ids), TaskComment.text.like("Результат: %")).order_by(TaskComment.id)):
                out[tid] = text.removeprefix("Результат: ").strip()
        return out

    # ---- «Хочет уйти»
    leave = await tasks_of(("leave",))
    left = {s.id: s for s in await db.scalars(select(Student).where(
        in_branch, Student.status == StudentStatus.LEFT, Student.left_at >= start, Student.left_at < end))}
    ids = set(leave) | set(left)
    studs = {s.id: s for s in await db.scalars(select(Student).where(Student.id.in_(ids)))} if ids else {}
    t_ids = [t.id for ts in leave.values() for t in ts]
    who, res = await people_of(t_ids), await results_of(t_ids)
    # no task (the methodist marked «ушёл» himself): responsible is who wrote the decision
    decided: dict[int, int] = {}
    lone = [i for i in ids if i not in leave]
    if lone:
        for sid, uid in await db.execute(select(AuditLog.entity_id, AuditLog.actor_id).where(
                AuditLog.entity == "student", AuditLog.entity_id.in_(lone), AuditLog.note.like("Ушёл %"),
                AuditLog.action.in_(("student.update", "student.leave_decision"))).order_by(AuditLog.id)):
            if uid:
                decided[sid] = uid
    uids = {u for v in who.values() for u in v} | set(decided.values())
    absent = await tasks_of(("absence1", "absence2"))
    a_ids = [t.id for ts in absent.values() for t in ts]
    a_who, a_res = await people_of(a_ids), await results_of(a_ids)
    uids |= {u for v in a_who.values() for u in v}
    names = await _names(db, uids)

    def people(task_list, m) -> str:
        return ", ".join(dict.fromkeys(names.get(u, "") for t in task_list for u in m.get(t.id, []) if names.get(u)))

    states = await student_states(db, studs)
    leave_rows = []
    for sid in ids:
        s = studs.get(sid)
        if s is None:
            continue
        ts = leave.get(sid, [])
        is_left = s.status == StudentStatus.LEFT
        open_ = any(t.status not in (TaskStatus.DONE, TaskStatus.CANCELLED) for t in ts)
        leave_rows.append({
            "student_id": s.id, "name": s.full_name, "state": "left" if is_left else "open" if open_ else "stays",
            "left_on": local(s.left_at).date().isoformat() if is_left and s.left_at else None,
            "reason": (s.leave_reason if is_left else None) or next((res[t.id] for t in reversed(ts) if t.id in res), None),
            "responsible": people(ts, who) or names.get(decided.get(sid), ""), "task_id": ts[-1].id if ts else None,
            "task_on": local(ts[-1].created_at).date().isoformat() if ts else None, **states.get(sid, {})})
    leave_rows.sort(key=lambda r: (r["left_on"] or "9", r["name"]))

    # ---- «Пропускал урок»
    a_studs = {s.id: s for s in await db.scalars(select(Student).where(Student.id.in_(set(absent))))} if absent else {}
    misses: dict[int, int] = {}
    if absent:
        for sid, n in await db.execute(
                select(Attendance.student_id, func.count()).join(Lesson, Lesson.id == Attendance.lesson_id)
                .where(Attendance.student_id.in_(set(absent)), Attendance.status.in_((AttendanceStatus.ABSENT, AttendanceStatus.EXCUSED)),
                       Lesson.status != LessonStatus.CANCELLED, Lesson.starts_at >= start, Lesson.starts_at < end)
                .group_by(Attendance.student_id)):
            misses[sid] = n
    a_states = await student_states(db, a_studs)
    absence_rows = []
    for sid, ts in absent.items():
        s = a_studs.get(sid)
        if s is None:
            continue
        absence_rows.append({
            "student_id": s.id, "name": s.full_name, "misses": misses.get(sid, 0),
            "reason": "; ".join(dict.fromkeys(a_res[t.id] for t in ts if t.id in a_res)) or None,
            "open": any(t.status not in (TaskStatus.DONE, TaskStatus.CANCELLED) for t in ts),
            "responsible": people(ts, a_who), "task_id": ts[-1].id,
            "task_on": local(ts[-1].created_at).date().isoformat(), **a_states.get(sid, {})})
    absence_rows.sort(key=lambda r: (-r["misses"], r["name"]))
    return {"period": [d1, d2], "leave": {"count": len(leave_rows), "rows": leave_rows},
            "absence": {"count": len(absence_rows), "rows": absence_rows}}


@router.get("/reports/tasks")
async def tasks_report(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                       branch_id: int | None = None) -> dict:
    return await tasks_data(db, actor, date_from, date_to, branch_id)


@router.get("/reports/tasks.xlsx")
async def tasks_xlsx(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                     branch_id: int | None = None, kind: str = "leave"):
    data = await tasks_data(db, actor, date_from, date_to, branch_id)
    d1, d2 = data["period"]
    if kind == "absence":
        return _xlsx("Пропускал урок", ["Ученик", "Статус", "Задача от", "Пропусков", "Причина", "Ответственный"],
                     [[r["name"], status_text(r), r["task_on"] or "", r["misses"], r["reason"] or "", r["responsible"]]
                      for r in data["absence"]["rows"]], f"absences-{d1}-{d2}.xlsx")
    state = {"left": "Ушёл", "open": "Решение не принято", "stays": "Остался"}
    return _xlsx("Хочет уйти", ["Ученик", "Статус", "Задача от", "Итог", "Когда ушёл", "Причина", "Ответственный"],
                 [[r["name"], status_text(r), r["task_on"] or "", state[r["state"]], r["left_on"] or "", r["reason"] or "", r["responsible"]]
                  for r in data["leave"]["rows"]],
                 f"leaving-{d1}-{d2}.xlsx")


def _sheet(title: str, who: str, cols, data: dict, name: str):
    d1, d2 = data["period"]
    rows = [[r["name"], *[r[k] if r[k] is not None else "" for k, _ in cols]] for r in data["rows"]]
    return _xlsx(title, [who, *[label for _, label in cols]], rows, f"{name}-{d1}-{d2}.xlsx")


@router.get("/reports/managers.xlsx")
async def managers_xlsx(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                        branch_id: int | None = None, manager_id: int | None = None):
    return _sheet("Менеджеры", "Менеджер", MANAGER_COLS,
                  await managers_data(db, actor, date_from, date_to, branch_id, manager_id), "managers")


@router.get("/reports/teachers.xlsx")
async def teachers_xlsx(db: DB, actor: Actor = require(*ADMIN), date_from: date | None = None, date_to: date | None = None,
                        branch_id: int | None = None, teacher_id: int | None = None):
    return _sheet("Учителя", "Учитель", TEACHER_COLS,
                  await teachers_data(db, actor, date_from, date_to, branch_id, teacher_id), "teachers")
