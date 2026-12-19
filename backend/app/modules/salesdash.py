"""«Дашборд» of a sales manager (owner, 18.12.2026: «отдел продаж — дашборд по задачам, как у админа филиала, по своим»):
only his own tasks — assigned to him or set by him: for today, overdue, without a date, done this week, with the
lists to move or close a task right there. No numbers of the branch."""
from datetime import time, timedelta

from fastapi import APIRouter
from sqlalchemy import or_, select

from app.core.deps import DB, Actor, require
from app.models import Lead, Task, TaskAssignee, TaskComment, User
from app.models.work import TaskStatus
from app.services.clock import at_local, end_of_local_day, local, now, today

router = APIRouter(tags=["dashboard"])
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)


def _d(dt) -> str | None:
    return local(dt).strftime("%d.%m.%Y %H:%M") if dt else None


@router.get("/sales-dashboard")
async def sales_dashboard(db: DB, actor: Actor = require("crm", "view")) -> dict:
    mine = or_(Task.creator_id == actor.id, Task.id.in_(select(TaskAssignee.task_id).where(TaskAssignee.user_id == actor.id)))
    d0 = today()
    monday = d0 - timedelta(days=d0.weekday())
    end_today = end_of_local_day(now())
    rows = list(await db.scalars(select(Task).where(Task.archived_at.is_(None), mine, or_(
        Task.status.in_(OPEN), Task.done_at >= at_local(monday, time(0)))).order_by(Task.due_at.nulls_last(), Task.id)))
    ids = [t.id for t in rows]
    who: dict[int, list[int]] = {}
    for tid, uid in (await db.execute(select(TaskAssignee.task_id, TaskAssignee.user_id).where(TaskAssignee.task_id.in_(ids or [0])))).all():
        who.setdefault(tid, []).append(uid)
    last: dict[int, str] = {}
    for tid, text in (await db.execute(select(TaskComment.task_id, TaskComment.text).where(TaskComment.task_id.in_(ids or [0]))
                                       .order_by(TaskComment.at))).all():
        last[tid] = text
    uids = {u for v in who.values() for u in v} | {t.creator_id for t in rows}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids or {0})))).all())
    leads = dict((await db.execute(select(Lead.id, Lead.full_name).where(Lead.id.in_(
        {t.link_id for t in rows if t.link_type == "lead" and t.link_id} or {0})))).all())
    t_now = now()

    def row(t: Task) -> dict:
        late = (d0 - local(t.due_at).date()).days if t.due_at and t.due_at < t_now else 0
        link = f"/crm?lead={t.link_id}" if t.link_type == "lead" and t.link_id else f"/tasks/{t.id}"
        return {"_id": t.id, "_link": f"/tasks/{t.id}", "_open": link, "_red": late > 0, "_task": t.status in OPEN, "title": t.title,
                "lead": leads.get(t.link_id) if t.link_type == "lead" else None,
                "who": ", ".join(sorted(names.get(u) or "" for u in who.get(t.id, []))) or None,
                "creator": "Программа" if t.auto_kind else names.get(t.creator_id), "due": _d(t.due_at),
                "late_days": late or None, "done": _d(t.done_at), "comment": (last.get(t.id) or "")[:200] or None}

    open_ = [t for t in rows if t.status in OPEN]
    lists = {
        "today": [row(t) for t in open_ if t.due_at and t_now <= t.due_at < end_today],
        "overdue": [row(t) for t in open_ if t.due_at and t.due_at < t_now],
        "nodate": [row(t) for t in open_ if not t.due_at],
        "later": [row(t) for t in open_ if t.due_at and t.due_at > end_today],
        "done": [row(t) for t in rows if t.status == TaskStatus.DONE],
    }
    cols = [("title", "Задача"), ("lead", "Лид"), ("creator", "Кто поставил"), ("due", "Срок"), ("late_days", "Дней просрочки"),
            ("comment", "Комментарий")]
    titles = {"today": "На сегодня", "overdue": "Просроченные", "nodate": "Без срока", "later": "Позже", "done": "Выполнено за неделю"}
    out_lists = {k: {"title": titles[k], "cols": [{"key": c, "title": n} for c, n in (cols if k != "done" else [*cols[:3], ("done", "Выполнено")])],
                     "rows": v} for k, v in lists.items()}
    n = {k: len(v) for k, v in lists.items()}
    cards = [
        {"key": "today", "title": "На сегодня", "value": n["today"], "sub": "задач", "color": "yellow" if n["today"] else "green", "list": "today"},
        {"key": "overdue", "title": "Просроченные", "value": n["overdue"], "sub": "задач",
         "color": "red" if n["overdue"] >= 3 else "yellow" if n["overdue"] else "green", "list": "overdue"},
        {"key": "nodate", "title": "Без срока", "value": n["nodate"], "sub": "задач", "color": "yellow" if n["nodate"] else "green", "list": "nodate"},
        {"key": "later", "title": "Позже", "value": n["later"], "sub": "задач", "color": "green", "list": "later"},
        {"key": "done", "title": "Выполнено", "value": n["done"], "sub": "за неделю", "color": "green", "list": "done"},
    ]
    return {"cards": cards, "lists": out_lists, "counts": n}
