"""Branch admin's dashboard (owner's ТЗ, 17.12.2026): the week's plan and fact, students, CRM totals, today's trials
and promised purchases, unmarked attendance, overdue tasks, payments and debtors, absences and the test schedule of
one branch. The admin sees only his branch; the director and the methodist both, with a switch. Every number is the
length of the list sent with it. The lists of students, attendance and absences are the methodist's, so the numbers
of the two dashboards are the same.
"""

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.permissions import NETWORK
from app.core.schemas import In
from app.models import (
    Role,
    Attempt, Attendance, Branch, Freeze, Group, GroupMember, Lead, LeadEvent, LeadStage, Lesson, Level, MethodistMark,
    Payment, Setting, Student, SubscriptionPackage, Task, TaskAssignee, TaskComment, Test, TestSession,
)
from app.models.learning import LessonStatus, StudentStatus
from app.models.plan import SalesPlan, SalesPlanNorm
from app.models.work import TaskStatus
from app.modules import methodist as md
from app.modules.work.debt import _debtors, debt_since
from app.services import crm as crm_svc
from app.services import plan as lesson_plan
from app.services.clock import at_local, local, local_range, now, today

router = APIRouter(tags=["branch-dashboard"])
SETTING = "branch_dash"
METRICS = {"leads": "Новые лиды", "trial_booked": "Записано на пробный", "trial_visited": "Пришли на пробный",
           "sales": "Новые ученики (купили)", "money": "Оплаты, тенге"}
DEFAULTS = {
    "rows": ["trial_booked", "trial_visited", "sales", "money"],
    "money_week": {},  # {branch id: ₸ a week}
    "workdays": 6,  # Mon–Sat
    "lead_red_hours": 2,
    "attendance_hours": 2,
    "pay_window_days": 3,
    "streak_limit": 3,
    "absence_limit": 3,
    "wait_days": 7,
    "tests_days": 3,
}
MODULE = "branchdash"


async def settings(db) -> dict:
    s = await db.scalar(select(Setting).where(Setting.key == SETTING))
    v = (s.value or {}).get("v") if s else None
    return {**DEFAULTS, **(v if isinstance(v, dict) else {})}


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _mine(c: md.Ctx):
    """Owner 24.12.2026: a sales manager's dashboard counts only his own leads (responsible or brought by him)."""
    me = getattr(c, "mine", None)
    return or_(Lead.assignee_id == me, Lead.owner_id == me) if me else None


def _branch_of(c: md.Ctx) -> int | None:
    return next(iter(c.branches)) if c.branches is not None and len(c.branches) == 1 else None


# ---------- 1. the week's plan ----------
async def _plan_week(db, c: md.Ctx, st: dict, week: date) -> dict:
    """The plan of the week = the «План» page's row of the week (or the norm in force); money from the settings."""
    branches = list(c.branches) if c.branches is not None else list(await db.scalars(select(Branch.id).where(Branch.archived_at.is_(None))))
    plan = {k: 0 for k in METRICS}
    for b in branches:
        p = await db.scalar(select(SalesPlan).where(SalesPlan.branch_id == b, SalesPlan.week_start == week))
        if p is not None:
            vals = {"leads": p.leads_plan, "trial_booked": p.trial_booked_plan, "trial_visited": p.trial_visited_plan, "sales": p.sales_plan}
        else:
            n = await db.scalar(select(SalesPlanNorm).where(SalesPlanNorm.branch_id == b, SalesPlanNorm.valid_from <= week)
                                .order_by(SalesPlanNorm.valid_from.desc()).limit(1))
            vals = {"leads": n.leads, "trial_booked": n.trial_booked, "trial_visited": n.trial_visited, "sales": n.sales} if n else {}
        share = 1
        if getattr(c, "mine", None):  # his share of the branch's plan
            from app.modules.crm.service import sales_managers

            share = max(1, len(await sales_managers(db, b)))
        for k, v in vals.items():
            plan[k] += round((v or 0) / share)
        plan["money"] += round(int((st["money_week"] or {}).get(str(b)) or 0) / share)
    days = [week + timedelta(days=i) for i in range(7)]
    s, e = at_local(week, time(0)), at_local(week + timedelta(days=7), time(0))
    fact = {k: [0] * 7 for k in METRICS}

    def add(key, at, n=1):
        i = (local(at).date() - week).days
        if 0 <= i < 7:
            fact[key][i] += n

    scope = [Lead.branch_id.in_(branches), crm_svc.not_return()]
    if _mine(c) is not None:
        scope = [_mine(c), crm_svc.not_return()]
    for (at,) in (await db.execute(select(Lead.created_at).where(Lead.created_at >= s, Lead.created_at < e, *scope))).all():
        add("leads", at)
    stages = {x.id: x for x in await db.scalars(select(LeadStage))}
    ids = {"trial_booked": [i for i, x in stages.items() if x.code == "trial_booked"],
           "trial_visited": [i for i, x in stages.items() if x.code == "trial_done"],
           "sales": [i for i, x in stages.items() if x.is_won]}
    to = LeadEvent.meta["to"].as_integer()
    for key, sids in ids.items():
        cond = (LeadEvent.kind == "stage") & to.in_(sids or [-1])
        if key == "sales":
            cond = or_(LeadEvent.kind == "sale", cond)
        for _, at in (await db.execute(select(Lead.id, func.min(LeadEvent.at)).join(LeadEvent, LeadEvent.lead_id == Lead.id)
                                       .where(LeadEvent.at >= s, LeadEvent.at < e, cond, *scope).group_by(Lead.id))).all():
            add(key, at)
    pay_scope = (Payment.student_id.in_(select(Lead.student_id).where(_mine(c), Lead.student_id.is_not(None)))
                 if _mine(c) is not None else Payment.branch_id.in_(branches))
    for at, amount in (await db.execute(select(Payment.paid_at, Payment.amount - Payment.refunded).where(
            pay_scope, Payment.paid_at >= s, Payment.paid_at < e,
            or_(Payment.source.is_(None), Payment.source != "import")))).all():
        add("money", at, int(amount or 0))
    wd = max(1, min(7, int(st["workdays"])))
    gone = 0 if c.today < week else wd if c.today > days[-1] else min(wd, c.today.weekday() + 1)
    rows = []
    for k in [r for r in st["rows"] if r in METRICS]:
        total = sum(fact[k])
        p_today = round(plan[k] * gone / wd)
        rows.append({"key": k, "metric": METRICS[k], "plan": plan[k], "plan_today": p_today, "fact": total,
                     "pct": round(100 * total / p_today) if p_today else None, "diff": total - p_today,
                     "_red": bool(p_today) and total < p_today * 0.8, "_yellow": bool(p_today) and p_today * 0.8 <= total < p_today,
                     "days": fact[k]})
    with_plan = [r for r in rows if r["plan_today"]]
    pct = round(sum(min(200, r["pct"]) for r in with_plan) / len(with_plan)) if with_plan else None
    names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    by_day = [{"metric": r["metric"], **{f"d{i}": r["days"][i] for i in range(7)}, "total": r["fact"]} for r in rows]
    for r in rows:
        r.pop("days")
    cols = [("metric", "Показатель"), ("plan", "План недели"), ("plan_today", "План на сегодня"), ("fact", "Факт"), ("pct", "% выполнения"),
            ("diff", "Расхождение")]
    day_cols = [("metric", "Показатель")] + [(f"d{i}", f"{names[i]} {days[i]:%d.%m}") for i in range(7)] + [("total", "Итого")]
    return {"week": week.isoformat(), "week_end": days[-1].isoformat(), "pct": pct, "lists": {
        "plan_week": md._list(f"План недели {week:%d.%m}–{days[-1]:%d.%m}", cols, rows),
        "plan_days": md._list("Факт по дням недели", day_cols, by_day)}}


# ---------- 3. CRM ----------
async def _crm(db, c: md.Ctx, st: dict) -> dict:
    t_now = now()
    q = select(Lead).where(Lead.created_at >= c.start, Lead.created_at < c.end, crm_svc.not_return())
    if _mine(c) is not None:
        q = q.where(_mine(c))
    elif c.branches is not None:
        q = q.where(or_(Lead.branch_id.in_(c.branches), Lead.branch_id.is_(None)))
    leads = list(await db.scalars(q.order_by(Lead.created_at)))
    ids = [x.id for x in leads]
    stages = {x.id: x for x in await db.scalars(select(LeadStage))}
    worked = set(await db.scalars(select(LeadEvent.lead_id).where(
        LeadEvent.lead_id.in_(ids), LeadEvent.actor_id.is_not(None),
        LeadEvent.kind.in_(("call", "note", "stage", "trial", "sale", "lost", "test"))).distinct())) if ids else set()
    booked_stage = {i for i, x in stages.items() if x.code in ("trial_booked", "trial_done") or x.is_won}
    booked = set(await db.scalars(select(LeadEvent.lead_id).where(LeadEvent.lead_id.in_(ids), LeadEvent.kind == "trial").distinct())) if ids else set()
    names = await md._names(db, {x.assignee_id or x.owner_id for x in leads})
    rows, unproc = [], []
    per_m: dict[str, list[int]] = {}
    per_s: dict[str, list[int]] = {}
    for x in leads:
        st_ = stages.get(x.stage_id)
        processed = x.id in worked or (st_ is not None and st_.code != "new")
        rec = x.trial_lesson_id is not None or x.id in booked or x.stage_id in booked_stage
        who = names.get(x.assignee_id or x.owner_id) or "Без ответственного"
        for d, key in ((per_m, who), (per_s, x.source or "—")):
            v = d.setdefault(key, [0, 0, 0])
            v[0] += 1
            v[1] += int(processed)
            v[2] += int(rec)
        hours = (t_now - x.created_at).total_seconds() / 3600
        r = {"_id": x.id, "_link": f"/crm/leads/{x.id}", "name": x.full_name, "source": x.source, "created": md._dt(x.created_at),
             "stage": st_.name if st_ else None, "manager": who, "hours": int(hours) if not processed else None,
             "_red": not processed and hours > st["lead_red_hours"]}
        rows.append(r)
        if not processed:
            unproc.append(r)
    total, done, rec_n = len(leads), sum(v[1] for v in per_m.values()), sum(v[2] for v in per_m.values())

    def table(d):
        return [{"name": k, "in": v[0], "done": v[1], "booked": v[2], "conv_done": f"{round(100 * v[1] / v[0])}%" if v[0] else "—",
                 "conv_booked": f"{round(100 * v[2] / v[0])}%" if v[0] else "—"} for k, v in sorted(d.items(), key=lambda kv: -kv[1][0])]
    tcols = [("name", "Название"), ("in", "Поступило"), ("done", "Обработано"), ("booked", "Записано"), ("conv_done", "% обработано"),
             ("conv_booked", "% записано")]
    lcols = [("name", "Лид"), ("source", "Источник"), ("created", "Поступил"), ("stage", "Этап"), ("manager", "Ответственный"),
             ("hours", "Без обработки, часов")]
    late = sum(1 for r in unproc if r["_red"])
    return {"in": total, "done": done, "booked": rec_n, "unprocessed": len(unproc), "late": late,
            "conv_done": round(100 * done / total) if total else None, "conv_booked": round(100 * rec_n / total) if total else None,
            "lists": {"crm_all": md._list("Лиды за период", lcols, rows),
                      "crm_unprocessed": md._list("Необработанные лиды", lcols, unproc),
                      "crm_booked": md._list("Записаны на пробный", lcols, [r for r, x in zip(rows, leads)
                                                                         if x.trial_lesson_id is not None or x.id in booked or x.stage_id in booked_stage]),
                      "crm_managers": md._list("CRM по менеджерам", tcols, table(per_m)),
                      "crm_sources": md._list("CRM по источникам", tcols, table(per_s))}}


# ---------- 5. today: trials and promised purchases ----------
async def _today(db, c: md.Ctx) -> dict:
    t_now = now()
    s, e = local_range(c.today, c.today)
    q = (select(Lead, Lesson).join(Lesson, Lesson.id == Lead.trial_lesson_id)
         .where(Lesson.starts_at >= s, Lesson.starts_at < e, Lesson.status != LessonStatus.CANCELLED, Lead.archived_at.is_(None)))
    if _mine(c) is not None:
        q = q.where(_mine(c))
    elif c.branches is not None:
        q = q.where(Lesson.branch_id.in_(c.branches))
    pairs = (await db.execute(q.order_by(Lesson.starts_at))).all()
    lids = [x.id for x, _ in pairs]
    came = {lid: st for lid, st in (await db.execute(select(Attendance.lead_id, Attendance.status).where(
        Attendance.lead_id.in_(lids), Attendance.lesson_id.in_([ls.id for _, ls in pairs])))).all()} if lids else {}
    reminded = set(await db.scalars(select(LeadEvent.lead_id).where(LeadEvent.lead_id.in_(lids), LeadEvent.kind == "trial",
                                                                    LeadEvent.meta["remind"].as_boolean().is_(True)))) if lids else set()
    booker = {}
    if lids:
        for lid, aid in (await db.execute(select(LeadEvent.lead_id, LeadEvent.actor_id).where(
                LeadEvent.lead_id.in_(lids), LeadEvent.kind == "trial", LeadEvent.actor_id.is_not(None)).order_by(LeadEvent.at))).all():
            booker[lid] = aid
    gnames = dict((await db.execute(select(Group.id, Group.name).where(Group.id.in_({ls.group_id for _, ls in pairs if ls.group_id})))).all()) if pairs else {}
    names = await md._names(db, set(booker.values()) | {x.assignee_id for x, _ in pairs})
    trials = []
    for x, ls in pairs:
        stt = came.get(x.id)
        status = ("Пришёл" if stt in ("present", "late") else "Не пришёл" if stt in ("absent", "excused")
                  else "Не пришёл" if ls.ends_at < t_now else "Ожидается")
        trials.append({"_id": x.id, "_link": f"/crm/leads/{x.id}", "_red": status == "Не пришёл",
                       "name": x.full_name + (f", {x.age}" if x.age else ""), "phone": x.phone or x.parent_phone,
                       "when": f"{local(ls.starts_at):%H:%M}, {gnames.get(ls.group_id) or 'индивидуально'}",
                       "by": names.get(booker.get(x.id) or x.assignee_id), "reminded": "Да" if x.id in reminded else "Нет",
                       "status": status, "_k": status})
    bq = select(Lead).where(Lead.buy_on == c.today)
    if _mine(c) is not None:
        bq = bq.where(_mine(c))
    elif c.branches is not None:
        bq = bq.where(Lead.branch_id.in_(c.branches))
    buyers = list(await db.scalars(bq.order_by(Lead.full_name)))
    stages = {x.id: x for x in await db.scalars(select(LeadStage))}
    levels = dict((await db.execute(select(Level.id, Level.name))).all())
    tl = dict((await db.execute(select(Lesson.id, Lesson.starts_at).where(Lesson.id.in_({x.trial_lesson_id for x in buyers if x.trial_lesson_id})))).all()) if buyers else {}
    paid_today = set(await db.scalars(select(Payment.student_id).where(Payment.paid_at >= s, Payment.paid_at < e))) if buyers else set()
    bnames = await md._names(db, {x.assignee_id for x in buyers})
    buys = []
    for x in buyers:
        stg = stages.get(x.stage_id)
        status = ("Купил" if (stg and stg.is_won) or (x.student_id and x.student_id in paid_today)
                  else "Отказался" if (stg and stg.is_lost) or x.archived_at else "Ожидается")
        buys.append({"_id": x.id, "_link": f"/crm/leads/{x.id}", "_red": status == "Ожидается" and local(t_now).hour >= 20,
                     "name": x.full_name + (f", {x.age}" if x.age else ""), "phone": x.phone or x.parent_phone,
                     "trial": md._d(tl.get(x.trial_lesson_id)), "course": levels.get(x.level_id), "who": bnames.get(x.assignee_id),
                     "status": status, "_k": status})
    tcols = [("name", "Имя, возраст"), ("phone", "Телефон"), ("when", "Время и группа пробного"), ("by", "Кто записал"),
             ("reminded", "Напоминание"), ("status", "Статус")]
    bcols = [("name", "Имя, возраст"), ("phone", "Телефон"), ("trial", "Дата пробного"), ("course", "Курс"), ("who", "Ответственный"),
             ("status", "Статус")]
    came_n = sum(1 for r in trials if r["_k"] == "Пришёл")
    bought = sum(1 for r in buys if r["_k"] == "Купил")
    pending = sum(1 for r in trials if r["_k"] == "Ожидается") + sum(1 for r in buys if r["_k"] == "Ожидается")
    missed = sum(1 for r in trials if r["_k"] == "Не пришёл") + sum(1 for r in buys if r["_k"] == "Ожидается" and local(t_now).hour >= 20)
    return {"trials": len(trials), "came": came_n, "buy": len(buys), "bought": bought, "pending": pending, "missed": missed,
            "lists": {"today_trials": md._list("Должны прийти на пробный сегодня", tcols, trials),
                      "today_buy": md._list("Должны купить сегодня", bcols, buys)}}


# ---------- 6. overdue tasks ----------
async def _tasks(db, c: md.Ctx) -> dict:
    q = (select(Task).where(Task.archived_at.is_(None), Task.due_at < now(),
                            Task.status.in_((TaskStatus.NEW, TaskStatus.IN_PROGRESS)), Task.link_type.is_distinct_from("lead")))
    if c.branches is not None:
        q = q.where(Task.branch_id.in_(c.branches))
    tasks = list(await db.scalars(q.order_by(Task.due_at)))
    tids = [t.id for t in tasks]
    who: dict[int, list[int]] = {}
    for tid, uid in (await db.execute(select(TaskAssignee.task_id, TaskAssignee.user_id).where(TaskAssignee.task_id.in_(tids)))).all() if tids else []:
        who.setdefault(tid, []).append(uid)
    last = {}
    if tids:
        for tid, text in (await db.execute(select(TaskComment.task_id, TaskComment.text).where(TaskComment.task_id.in_(tids)).order_by(TaskComment.at))).all():
            last[tid] = text
    names = await md._names(db, {u for v in who.values() for u in v} | {t.creator_id for t in tasks})
    rows = []
    for t in tasks:
        late = (c.today - local(t.due_at).date()).days
        rows.append({"_id": t.id, "_link": f"/tasks/{t.id}", "_red": True, "_task": True, "title": t.title,
                     "who": ", ".join(sorted(names.get(u) or "" for u in who.get(t.id, []))) or None,
                     "creator": "Программа" if t.auto_kind else names.get(t.creator_id), "due": md._d(t.due_at), "late_days": late,
                     "comment": (last.get(t.id) or "")[:200] or None})
    cols = [("title", "Задача"), ("who", "Исполнитель"), ("creator", "Кто поставил"), ("due", "Срок"), ("late_days", "Дней просрочки"),
            ("comment", "Комментарий")]
    return {"overdue": len(rows), "lists": {"tasks_overdue": md._list("Просроченные задачи", cols, rows)}}


# ---------- 7. payments and debtors ----------
async def _payments(db, c: md.Ctx, st: dict) -> dict:
    studs = list(await db.scalars(select(Student).where(Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE,
                                                        c.branch_ok(Student.branch_id), Student.lessons_left >= 0)))
    sg = await md._student_groups(db, [s.id for s in studs])
    horizon = local_range(c.today, c.today + timedelta(days=int(st["pay_window_days"])))[1]
    coming: dict[int, list[datetime]] = {}
    gids = {v[0] for v in sg.values()}
    if gids:
        for gid, at in (await db.execute(select(Lesson.group_id, Lesson.starts_at).where(
                Lesson.group_id.in_(gids), Lesson.status != LessonStatus.CANCELLED, Lesson.starts_at >= now(),
                Lesson.starts_at < horizon).order_by(Lesson.starts_at))).all():
            coming.setdefault(gid, []).append(at)
    due_soon = []
    for s in studs:
        g = sg.get(s.id)
        if not g:
            continue
        ls = coming.get(g[0], [])
        if len(ls) > s.lessons_left:  # the balance runs out within the window: he pays by the first lesson not covered
            due_soon.append((s, ls[s.lessons_left]))
    debtors = [(s, await debt_since(db, s.id)) for s in await db.scalars(_debtors(c.branches).order_by(Student.full_name))]
    allsids = [s.id for s, _ in due_soon] + [s.id for s, _ in debtors]
    sg.update(await md._student_groups(db, [s.id for s, _ in debtors]))
    phones = await md._parent_phones(db, c, allsids)
    teachers = await md._names(db, {v[2] for v in sg.values()})
    last_pay = {}
    if allsids:
        for sid, amount, disc, lessons, pkg in (await db.execute(select(Payment.student_id, Payment.amount, Payment.discount, Payment.lessons,
                                                                        Payment.package_id).where(
                Payment.student_id.in_(allsids), Payment.category == "course").order_by(Payment.paid_at))).all():
            last_pay[sid] = (amount + (disc or 0), lessons, pkg)
    pkgs = dict((await db.execute(select(SubscriptionPackage.id, SubscriptionPackage.name))).all())
    month = c.today.strftime("%Y-%m")
    marks = {m.student_id: m for m in await db.scalars(select(MethodistMark).where(
        MethodistMark.kind == "pay", MethodistMark.ref == month, MethodistMark.student_id.in_(allsids)))} if allsids else {}

    def row(s: Student, due: date | None, late: int, debt: int | None):
        g = sg.get(s.id)
        lp = last_pay.get(s.id)
        m = marks.get(s.id)
        contacted = bool(m and m.status == "closed")
        return {"_id": s.id, "_link": f"/students/{s.id}", "_ref": month, "_mark": {"contacted": contacted, "comment": m.comment if m else None},
                "_red": late > 0, "name": s.full_name, "group": f"{g[1]}, {teachers.get(g[2]) or ''}".strip(", ") if g else None,
                "parent": phones.get(s.id), "package": (pkgs.get(lp[2]) if lp and lp[2] else f"{lp[1]} уроков" if lp else None),
                "amount": debt if debt is not None else (lp[0] if lp else None), "due": md._d(due), "late": late,
                "contacted": (f"Да, {md._d(m.updated_at)}" + (f": {m.comment}" if m.comment else "")) if contacted else "Нет"}

    soon_rows = [row(s, local(at).date(), 0, None) for s, at in sorted(due_soon, key=lambda x: x[1])]
    debt_rows = []
    total = 0
    for s, since in debtors:
        debt = -s.lessons_left * (s.balance_lesson_price or 0)
        total += debt
        debt_rows.append(row(s, local(since).date() if since else None, (c.today - local(since).date()).days if since else 0, debt))
    debt_rows.sort(key=lambda r: -r["late"])
    cols = [("name", "Ученик"), ("group", "Группа, учитель"), ("parent", "Телефон родителя"), ("package", "Абонемент"),
            ("amount", "Сумма, тенге"), ("due", "Срок оплаты"), ("late", "Дней просрочки"), ("contacted", "Связались")]
    return {"soon": len(soon_rows), "debtors": len(debt_rows), "debt_sum": total, "lists": {
        "pay_soon": md._list(f"Должны оплатить в ближайшие {st['pay_window_days']} дня", cols, soon_rows),
        "pay_debtors": md._list("Должники", cols, debt_rows)}}


# ---------- 9. the test schedule ----------
async def _tests(db, c: md.Ctx, groups: list[Group], st: dict) -> dict:
    gmap = {g.id: g for g in groups}
    if not gmap:
        return {"count": 0, "soon": 0, "lists": {"tests": md._list("График тестов", [], [])}}
    start = min(c.start, local_range(c.today, c.today)[0])
    end = max(c.end, local_range(c.today, c.today + timedelta(days=30))[1])
    lessons = list(await db.scalars(select(Lesson).where(
        Lesson.group_id.in_(gmap), Lesson.status != LessonStatus.CANCELLED, Lesson.is_support.is_(False), Lesson.is_trial.is_(False),
        Lesson.starts_at >= start, Lesson.starts_at < end).order_by(Lesson.starts_at)))
    days = await lesson_plan.test_day(db, lessons)
    lessons = [x for x in lessons if x.id in days]
    fc = await lesson_plan.forecast(db, lessons)
    sess = {}
    if lessons:
        for lid, sid, tid, status in (await db.execute(select(TestSession.lesson_id, TestSession.id, TestSession.test_id, TestSession.status)
                                                      .where(TestSession.lesson_id.in_([x.id for x in lessons]), TestSession.archived_at.is_(None)))).all():
            sess[lid] = (sid, tid, status)
    members = dict((await db.execute(select(GroupMember.group_id, func.count()).where(
        GroupMember.group_id.in_(gmap), GroupMember.left_on.is_(None)).group_by(GroupMember.group_id))).all())
    names = await md._names(db, {g.teacher_id for g in groups})
    levels = dict((await db.execute(select(Level.id, Level.name))).all())
    rows = []
    for x in lessons:
        g = gmap[x.group_id]
        d = (local(x.starts_at).date() - c.today).days
        result = None
        if x.id in sess and sess[x.id][2] == "finished":
            sid, tid, _ = sess[x.id]
            t = await db.get(Test, tid)
            from app.models import Question
            top = await db.scalar(select(func.coalesce(func.sum(Question.points), 0)).where(Question.test_id == tid, Question.archived_at.is_(None))) or t.max_score or 100
            lim = md.THRESHOLDS.get(t.kind, 0)
            scores = list(await db.scalars(select(Attempt.score).where(Attempt.session_id == sid, Attempt.status == "done", Attempt.trial.is_(False))))
            low = sum(1 for sc in scores if 100 * sc / top < lim)
            result = f"сдали {len(scores)}, ниже порога {low}"
        row = fc.get(x.id, ({}, False))[0]
        rows.append({"_id": x.id, "_link": f"/groups/{g.id}", "_yellow": 0 <= d <= st["tests_days"],
                     "when": f"{md._d(x.starts_at)}, {local(x.starts_at):%H:%M}", "kind": days[x.id], "group": g.name,
                     "teacher": names.get(g.teacher_id), "level": " · ".join(v for v in (levels.get(x.level_id), row.get("title")) if v),
                     "members": members.get(g.id, 0), "days": d if d >= 0 else None, "result": result})
    cols = [("when", "Дата и время теста"), ("kind", "Тип теста"), ("group", "Группа"), ("teacher", "Учитель"), ("level", "Уровень, урок"),
            ("members", "Учеников"), ("days", "До теста, дней"), ("result", "Итог")]
    soon = sum(1 for r in rows if r["_yellow"])
    return {"count": len(rows), "soon": soon, "lists": {"tests": md._list("График тестов", cols, rows),
                                                         "tests_soon": md._list(f"Тесты в ближайшие {st['tests_days']} дня", cols, [r for r in rows if r["_yellow"]])}}


async def _students(db, c: md.Ctx, groups, st: dict) -> dict:
    out = await md._students(db, c, groups, {"wait_days": st["wait_days"]})
    lists = out["lists"]
    left = [r["_id"] for r in lists["students_left"]["rows"]]
    reasons = dict((await db.execute(select(Student.id, Student.leave_reason).where(Student.id.in_(left)))).all()) if left else {}
    for r in lists["students_left"]["rows"]:
        r["reason"] = reasons.get(r["_id"])
    lists["students_left"]["cols"].append({"key": "reason", "title": "Причина ухода"})
    fr = [r["_id"] for r in lists["students_frozen"]["rows"]]
    back = {}
    if fr:
        for sid, end in (await db.execute(select(Freeze.student_id, func.coalesce(Freeze.ended_early_on, Freeze.ends_on))
                                          .where(Freeze.student_id.in_(fr)).order_by(Freeze.starts_on))).all():
            back[sid] = end
    for r in lists["students_frozen"]["rows"]:
        b = back.get(r["_id"])
        r["back"] = md._d(b + timedelta(days=1)) if b else None
        r["_red"] = bool(b and b < c.today)
    lists["students_frozen"]["cols"].append({"key": "back", "title": "Дата возвращения"})
    out["frozen_late"] = sum(1 for r in lists["students_frozen"]["rows"] if r.get("_red"))
    return out


async def build(db, c: md.Ctx, week: date | None = None) -> dict:
    st = await settings(db)
    groups = await md._groups(db, c)
    th = {**md.DEFAULTS, "attendance_hours": st["attendance_hours"], "absence_limit": st["absence_limit"], "wait_days": st["wait_days"]}
    wk = _monday(week or c.date_to)
    pw = await _plan_week(db, c, st, wk)
    studs = await _students(db, c, groups, st)
    crm = await _crm(db, c, st)
    att = await md._attendance(db, c, groups, th)
    tod = await _today(db, c)
    tasks = await _tasks(db, c)
    pay = await _payments(db, c, st)
    ab = await md._absences(db, c, groups, th)
    for r in ab["lists"]["absences"]["rows"]:
        r["_red"] = r["streak"] > st["streak_limit"]
    ab["streak"] = sum(1 for r in ab["lists"]["absences"]["rows"] if r["_red"])
    ab["lists"]["absences_streak"] = {"title": f"Пропусков подряд больше {st['streak_limit']}", "cols": ab["lists"]["absences"]["cols"],
                                      "rows": [r for r in ab["lists"]["absences"]["rows"] if r["_red"]]}
    tests = await _tests(db, c, groups, st)
    pct = pw["pct"]
    hour = local(now()).hour
    cards = [
        {"key": "today", "title": "Сегодня", "value": f"{tod['came']}/{tod['trials']} · {tod['bought']}/{tod['buy']}",
         "sub": "пришли на пробный · купили", "color": "red" if tod["missed"] and hour >= 20 else "green" if not tod["pending"] and not tod["missed"] else "yellow",
         "list": "today_trials"},
        {"key": "plan", "title": "План недели", "value": f"{pct}%" if pct is not None else "—", "sub": "выполнения на сегодня",
         "color": "green" if pct is None or pct >= 100 else "yellow" if pct >= 80 else "red", "list": "plan_week"},
        {"key": "students", "title": "Ученики", "value": studs["active"],
         "sub": f"новых {studs['new']} · ушли {studs['left']} · пауза {studs['frozen']} · ждут {studs['waiting']}",
         "color": "red" if studs["long_wait"] else "green", "list": "students_waiting" if studs["long_wait"] else "students_active"},
        {"key": "crm", "title": "CRM", "value": f"{crm['in']} / {crm['done']} / {crm['booked']}", "sub": "поступило / обработано / записано",
         "color": "red" if crm["late"] else "yellow" if crm["unprocessed"] else "green", "list": "crm_unprocessed" if crm["unprocessed"] else "crm_all"},
        {"key": "attendance", "title": "Посещаемость не отмечена", "value": att["unmarked"], "sub": "уроков",
         "color": md._color(att["unmarked"], 1, 3), "list": "att_unmarked"},
        {"key": "tasks", "title": "Просроченные задачи", "value": tasks["overdue"], "sub": "задач",
         "color": md._color(tasks["overdue"], 1, 3), "list": "tasks_overdue"},
        {"key": "payments", "title": "Оплаты", "value": pay["debtors"], "sub": f"должников · {pay['debt_sum']:,} ₸ · скоро платят {pay['soon']}".replace(",", " "),
         "color": "red" if pay["debtors"] else "green", "list": "pay_debtors" if pay["debtors"] else "pay_soon"},
        {"key": "absences", "title": f"Пропуски больше {st['absence_limit']}", "value": ab["not_contacted"], "sub": "не связались",
         "color": "red" if ab["not_contacted"] else "green", "list": "absences_open"},
    ]
    lists = {}
    for part in (pw, studs, crm, att, tod, tasks, pay, ab, tests):
        lists.update(part.pop("lists"))
    return {"period": {"from": c.date_from.isoformat(), "to": c.date_to.isoformat()}, "settings": st, "cards": cards, "plan": pw,
            "students": studs, "crm": crm, "attendance": att, "today": tod, "tasks": tasks, "payments": pay, "absences": ab,
            "tests": tests, "lists": lists, "metrics": METRICS}


def _ctx(actor: Actor, branch_id, date_from, date_to, teacher_id=None, group_id=None) -> md.Ctx:
    if date_from is None and date_to is None:  # the current week by default
        date_from = _monday(today())
    return md.Ctx(actor, branch_id, date_from, date_to, teacher_id, None, group_id, module=MODULE)


@router.get("/branch-dashboard")
async def dashboard(db: DB, actor: Actor = require(MODULE, "view"), branch_id: int | None = None,
                    date_from: date | None = Query(default=None, alias="from"), date_to: date | None = Query(default=None, alias="to"),
                    week: date | None = None, teacher_id: int | None = None, group_id: int | None = None) -> dict:
    out = await build(db, _ctx(actor, branch_id, date_from, date_to, teacher_id, group_id), week)
    out["can_edit"] = actor.can(MODULE, "edit")
    out["can_settings"] = actor.scope(MODULE, "edit") == NETWORK
    allowed = actor.branches_for(MODULE, "view")
    out["branches"] = [{"id": i, "name": n} for i, n in (await db.execute(select(Branch.id, Branch.name).where(
        Branch.archived_at.is_(None), Branch.id.in_(allowed) if allowed is not None else True).order_by(Branch.id))).all()]
    return out


@router.get("/branch-dashboard/export")
async def export(db: DB, actor: Actor = require(MODULE, "view"), list_key: str = Query(alias="list", max_length=40),
                 branch_id: int | None = None, date_from: date | None = Query(default=None, alias="from"),
                 date_to: date | None = Query(default=None, alias="to"), week: date | None = None) -> StreamingResponse:
    data = await build(db, _ctx(actor, branch_id, date_from, date_to), week)
    lst = data["lists"].get(list_key)
    if lst is None:
        raise not_found("Список")
    return md.xlsx(lst, f"branch-{list_key}.xlsx")


class SettingsIn(In):
    rows: list[str] = Field(min_length=1, max_length=5)
    money_week: dict[str, int] = Field(default_factory=dict)
    workdays: int = Field(ge=1, le=7)
    lead_red_hours: int = Field(ge=1, le=48)
    attendance_hours: int = Field(ge=1, le=72)
    pay_window_days: int = Field(ge=1, le=14)
    streak_limit: int = Field(ge=1, le=20)
    absence_limit: int = Field(ge=1, le=20)
    wait_days: int = Field(ge=1, le=90)
    tests_days: int = Field(ge=1, le=14)


@router.put("/branch-dashboard/settings")
async def put_settings(body: SettingsIn, db: DB, actor: Actor = require(MODULE, "edit")) -> dict:
    if actor.scope(MODULE, "edit") != NETWORK:
        raise forbidden("План недели и пороги меняет директор")
    if any(r not in METRICS for r in body.rows):
        raise bad_request("Неизвестный показатель")
    if any(not k.isdigit() or v < 0 or v > 10**10 for k, v in body.money_week.items()):
        raise bad_request("План оплат: сумма в тенге по филиалу")
    s = await db.scalar(select(Setting).where(Setting.key == SETTING))
    before = s.value if s else None
    if s is None:
        s = Setting(key=SETTING, value={"v": {}})
        db.add(s)
    s.value, s.updated_by = {"v": body.model_dump()}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="branchdash.settings", entity="setting", entity_id=s.id, ip=actor.ip,
                      before=before, after=s.value)
    await db.commit()
    return await settings(db)


class MarkIn(In):
    kind: str = Field(pattern="^(absence|pay)$")
    student_id: int
    ref: str = Field(pattern=r"^\d{4}-\d{2}$")
    contacted: bool
    comment: str | None = Field(default=None, max_length=1000)


@router.put("/branch-dashboard/marks")
async def put_mark(body: MarkIn, db: DB, actor: Actor = require(MODULE, "edit")) -> dict:
    s = await db.get(Student, body.student_id)
    allowed = actor.branches_for(MODULE, "edit")
    if s is None or (allowed is not None and s.branch_id not in allowed):
        raise not_found("Ученик")
    m = await db.scalar(select(MethodistMark).where(MethodistMark.kind == body.kind, MethodistMark.student_id == s.id,
                                                    MethodistMark.ref == body.ref))
    if m is None:
        m = MethodistMark(kind=body.kind, student_id=s.id, ref=body.ref, status="new")
        db.add(m)
    m.status = "closed" if body.contacted else "new"
    m.comment = (body.comment or "").strip() or None
    m.updated_by = actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action=f"branchdash.{body.kind}", entity="student", entity_id=s.id, branch_id=s.branch_id,
                      ip=actor.ip, after={"ref": body.ref, "contacted": body.contacted})
    await db.commit()
    return {"status": m.status}


@router.get("/branch-dashboard/students/{student_id}/absences")
async def student_absences(student_id: int, db: DB, actor: Actor = require(MODULE, "view"), month: str | None = None) -> dict:
    """«Пропуски больше 3» → a student (owner, 17.12.2026): every missed lesson of the month and all his tasks with the reason."""
    from app.models import Attendance, Group, Lesson, Task, TaskAssignee, TaskComment, User

    s = await db.get(Student, student_id)
    allowed = actor.branches_for(MODULE, "view")
    if s is None or (allowed is not None and s.branch_id not in allowed):
        raise not_found("Ученик")
    try:
        first = date.fromisoformat(f"{month}-01") if month else today().replace(day=1)
    except ValueError:
        raise bad_request("Месяц в виде ГГГГ-ММ") from None
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    start, end = local_range(first, last)
    misses = []
    for st, comment, at, gname in (await db.execute(
            select(Attendance.status, Attendance.comment, Lesson.starts_at, Group.name).join(Lesson, Lesson.id == Attendance.lesson_id)
            .outerjoin(Group, Group.id == Lesson.group_id)
            .where(Attendance.student_id == s.id, Attendance.status.in_(("absent", "excused")), Lesson.status != LessonStatus.CANCELLED,
                   Lesson.starts_at >= start, Lesson.starts_at < end).order_by(Lesson.starts_at))).all():
        misses.append({"at": local(at).strftime("%d.%m %H:%M"), "group": gname, "excused": st == "excused", "reason": comment})
    tasks = list(await db.scalars(select(Task).where(Task.link_type == "student", Task.link_id == s.id, Task.archived_at.is_(None))
                                  .order_by(Task.created_at.desc()).limit(40)))
    ids = [t.id for t in tasks]
    who: dict[int, list[int]] = {}
    comments: dict[int, list[dict]] = {}
    if ids:
        for tid, uid in await db.execute(select(TaskAssignee.task_id, TaskAssignee.user_id).where(TaskAssignee.task_id.in_(ids))):
            who.setdefault(tid, []).append(uid)
        for c in await db.scalars(select(TaskComment).where(TaskComment.task_id.in_(ids)).order_by(TaskComment.id)):
            comments.setdefault(c.task_id, []).append({"at": local(c.at).strftime("%d.%m %H:%M"), "author_id": c.author_id, "text": c.text})
    uids = {u for v in who.values() for u in v} | {c["author_id"] for v in comments.values() for c in v}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids or {0})))).all())
    status_ru = {"new": "Новая", "in_progress": "В работе", "review": "На проверке", "done": "Выполнена", "cancelled": "Отменена"}
    out_tasks = []
    for t in tasks:
        cs = comments.get(t.id, [])
        result = next((c["text"].removeprefix("Результат: ").strip() for c in reversed(cs) if c["text"].startswith("Результат: ")), None)
        out_tasks.append({
            "id": t.id, "title": t.title, "description": t.description, "absence": (t.auto_kind or "").startswith("absence"),
            "created": local(t.created_at).strftime("%d.%m.%Y"), "due": local(t.due_at).strftime("%d.%m.%Y") if t.due_at else None,
            "status": status_ru.get(str(t.status), str(t.status)), "done": str(t.status) in ("done", "cancelled"),
            "responsible": ", ".join(names.get(u, "") for u in who.get(t.id, [])), "reason": result,
            "comments": [{"at": c["at"], "author": names.get(c["author_id"], ""), "text": c["text"]} for c in cs if not c["text"].startswith("Результат: ")],
            "link": f"/tasks/{t.id}"})
    out_tasks.sort(key=lambda x: not x["absence"])
    return {"student": {"id": s.id, "name": s.full_name}, "month": first.strftime("%Y-%m"), "misses": misses,
            "excused": sum(m["excused"] for m in misses), "tasks": out_tasks}


# ---------- notifications ----------
async def notify(db, evening: bool) -> int:
    """9:00 the day's summary to the branch admins; 18:00 the day by the week's plan."""
    from app.services import retention
    from app.services.messaging import notify_user

    sent = 0
    for b in await db.scalars(select(Branch.id).where(Branch.archived_at.is_(None))):
        admins = [u for u, br in await retention._with_role(db, Role.code == "branch_admin") if b in br]
        if not admins:
            continue
        actor = _BranchActor(b)
        c = md.Ctx(actor, b, _monday(today()), today(), None, None, None, module=MODULE)
        d = await build(db, c)
        if evening:
            rows = d["lists"]["plan_week"]["rows"]
            body = "; ".join(f"{r['metric']}: {r['fact']} из {r['plan_today']}" for r in rows) or "План недели не задан"
            title = "Итог дня по плану недели"
        else:
            body = (f"пробных сегодня {d['today']['trials']}, должны купить {d['today']['buy']}, должников {d['payments']['debtors']}, "
                    f"просроченных задач {d['tasks']['overdue']}, пропуски подряд {d['absences']['streak']}")
            title = "Дашборд филиала на сегодня"
        for uid in admins:
            await notify_user(db, uid, "task", title, body=body, link="/dashboard?tab=branch")
            sent += 1
    return sent


class _BranchActor:
    def __init__(self, b: int):
        self.b = b

    def branches_for(self, module, action):
        return {self.b}

    def can(self, module, action):
        return False


async def sales(db, actor: Actor) -> dict:
    """The sales manager's «Дашборд» (owner 24.12.2026): like the branch admin's, only his own figures."""
    c = md.Ctx(actor, None, _monday(today()), None, None, None, None, module="crm")
    c.mine = actor.id
    st = await settings(db)
    pw = await _plan_week(db, c, st, _monday(c.date_to))
    crm = await _crm(db, c, st)
    tod = await _today(db, c)
    for part in (pw, crm, tod):
        part["lists"].pop("crm_managers", None)
    hour = local(now()).hour
    pct = pw["pct"]
    cards = [
        {"key": "trials", "title": "Сегодня", "value": f"{tod['came']}/{tod['trials']} · {tod['bought']}/{tod['buy']}",
         "sub": "пришли на пробный · купили", "color": "red" if tod["missed"] and hour >= 20 else "green" if not tod["pending"] and not tod["missed"] else "yellow",
         "list": "today_trials"},
        {"key": "plan", "title": "Мой план недели", "value": f"{pct}%" if pct is not None else "—", "sub": "выполнения на сегодня",
         "color": "green" if pct is None or pct >= 100 else "yellow" if pct >= 80 else "red", "list": "plan_week"},
        {"key": "crm", "title": "Мои лиды", "value": f"{crm['in']} / {crm['done']} / {crm['booked']}", "sub": "поступило / обработано / записано",
         "color": "red" if crm["late"] else "yellow" if crm["unprocessed"] else "green", "list": "crm_unprocessed" if crm["unprocessed"] else "crm_all"},
    ]
    lists = {}
    for part in (pw, crm, tod):
        lists.update(part.pop("lists"))
    return {"cards": cards, "lists": lists}
