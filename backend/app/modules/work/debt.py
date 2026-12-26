"""Work with debtors (owner, 11.12.2026).

A student whose balance is below zero for N days (setting debt_task_days) gets a task «Связаться с должником» for the
admins of his branch. In the task the admin writes how the call went: promised to pay by a date (the task waits
until that day), did not answer (the task comes back tomorrow) or refuses (the task is closed). When the student
pays and the balance is no longer below zero, the task closes by itself. The page «Должники» lists them all."""
from datetime import date, time, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, not_found
from app.core.schemas import In
from app.models import Branch, Payment, Role, Student, Task, TaskAssignee, TaskComment, User
from app.models.identity import UserRole
from app.models.learning import BalanceEntry, StudentStatus
from app.models.work import TaskStatus
from app.services import retention
from app.services.clock import at_local, local, now, today
from app.services.messaging import notify_user
from app.services.values import setting

router = APIRouter(tags=["tasks"])
KIND = "debt"
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)
RESULTS = {"promised": "Обещал оплатить", "no_answer": "Не дозвонился", "refused": "Отказывается платить"}
QUIET_DAYS = 30  # after «отказывается» the same student is not brought up again for a month


def _debtors(branches: set[int] | None = None):
    q = select(Student).where(Student.archived_at.is_(None), Student.lessons_left < 0,
                              Student.status.in_((StudentStatus.ACTIVE, StudentStatus.FROZEN)))
    return q.where(Student.branch_id.in_(branches)) if branches is not None else q


async def debt_since(db, student_id: int):
    """The moment the balance went below zero and has stayed there."""
    ok = await db.scalar(select(func.max(BalanceEntry.at)).where(BalanceEntry.student_id == student_id, BalanceEntry.lessons_after >= 0))
    q = select(func.min(BalanceEntry.at)).where(BalanceEntry.student_id == student_id, BalanceEntry.lessons_after < 0)
    return await db.scalar(q.where(BalanceEntry.at > ok) if ok else q)


async def _open_task(db, student_id: int) -> Task | None:
    return await db.scalar(select(Task).where(Task.auto_kind == KIND, Task.link_type == "student", Task.link_id == student_id,
                                              Task.archived_at.is_(None), Task.status.in_(OPEN)).order_by(Task.id.desc()).limit(1))


async def control(db) -> dict:
    """Makes the tasks for new debtors and closes the tasks of those who paid."""
    out = {"made": 0, "closed": 0}
    t = now()
    for task in await db.scalars(select(Task).where(Task.auto_kind == KIND, Task.archived_at.is_(None), Task.status.in_(OPEN))):
        s = await db.get(Student, task.link_id)
        if s is None or s.archived_at is not None or s.lessons_left >= 0 or s.status not in (StudentStatus.ACTIVE, StudentStatus.FROZEN):
            task.status, task.done_at = TaskStatus.DONE, t
            db.add(TaskComment(task_id=task.id, author_id=task.creator_id, at=t,
                               text="Долг погашен" if s is not None and s.lessons_left >= 0 else "Ученик больше не учится"))
            out["closed"] += 1
    days = await setting(db, "debt_task_days")
    if days is None or int(days) < 0:
        return out
    owners = list(await db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
                                   .where(Role.code == "owner", User.is_active.is_(True), User.archived_at.is_(None)).order_by(User.id)))
    for s in await db.scalars(_debtors().order_by(Student.id)):
        if await _open_task(db, s.id):
            continue
        last = await db.scalar(select(func.max(Task.done_at)).where(Task.auto_kind == KIND, Task.link_type == "student", Task.link_id == s.id,
                                                                    Task.extra["result"].as_string() == "refused"))
        if last and last > t - timedelta(days=QUIET_DAYS):
            continue
        since = await debt_since(db, s.id)
        if since is None or since > t - timedelta(days=int(days)):
            continue
        who = await retention.branch_admins(db, s.branch_id)
        creator = owners[0] if owners else (who[0] if who else None)
        if not who or creator is None:
            continue
        paid = await db.scalar(select(func.max(Payment.paid_at)).where(Payment.student_id == s.id))
        task = Task(title=f"Связаться с должником: {s.full_name}"[:255], creator_id=creator, branch_id=s.branch_id, priority="high",
                    status=TaskStatus.NEW, due_at=t + timedelta(days=1), link_type="student", link_id=s.id, auto_kind=KIND,
                    extra={"student_id": s.id, "tries": 0},
                    description=f"Долг: {-s.lessons_left} ур. с {local(since):%d.%m.%Y}. "
                                + (f"Последняя оплата {local(paid):%d.%m.%Y}." if paid else "Оплат не было.")
                                + " Свяжитесь и запишите итог: обещал оплатить, не дозвонились или отказывается.")
        db.add(task)
        await db.flush()
        for uid in who:
            db.add(TaskAssignee(task_id=task.id, user_id=uid))
            await notify_user(db, uid, "task", f"Новая задача: {task.title}", link=f"/tasks/{task.id}")
        out["made"] += 1
    return out


async def view(db, t: Task) -> dict:
    x = t.extra or {}
    s = await db.get(Student, t.link_id) if t.link_id else None
    since = await debt_since(db, s.id) if s and s.lessons_left < 0 else None
    paid = await db.scalar(select(func.max(Payment.paid_at)).where(Payment.student_id == s.id)) if s else None
    return {"student_id": s.id if s else None, "student": s.full_name if s else None, "lessons": -s.lessons_left if s and s.lessons_left < 0 else 0,
            "since": since, "last_payment_at": paid, "result": x.get("result"), "promise_date": x.get("promise_date"), "tries": x.get("tries") or 0}


class ResultIn(In):
    result: str = Field(pattern="^(promised|no_answer|refused)$")
    promise_date: date | None = None
    text: str | None = Field(default=None, max_length=2000)


@router.post("/tasks/{task_id}/debt-result")
async def debt_result(task_id: int, body: ResultIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.work.router import _out, _seen

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    if t.status not in OPEN:
        raise bad_request("Задача уже закрыта")
    x = dict(t.extra or {})
    text = (body.text or "").strip()
    line = RESULTS[body.result]
    if body.result == "promised":
        if body.promise_date is None or not (today() <= body.promise_date <= today() + timedelta(days=60)):
            raise bad_request("Укажите дату, до которой обещал оплатить: от сегодня до 60 дней вперёд")
        line += f" до {body.promise_date:%d.%m.%Y}"
        x["promise_date"] = body.promise_date.isoformat()
        t.due_at, t.status = at_local(body.promise_date, time(10)), TaskStatus.IN_PROGRESS
    elif body.result == "no_answer":
        x["tries"] = int(x.get("tries") or 0) + 1
        t.due_at, t.status = at_local(today() + timedelta(days=1), time(10)), TaskStatus.IN_PROGRESS
    else:
        if len(text) < 5:
            raise bad_request("Напишите, что сказал клиент")
        t.status, t.done_at = TaskStatus.DONE, now()
    x["result"] = body.result
    t.extra = x
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=(line + (f". {text}" if text else ""))[:4000]))
    await write_audit(db, actor_id=actor.id, action="task.debt_result", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip,
                      after={"result": body.result, "promise_date": x.get("promise_date") if body.result == "promised" else None})
    await db.commit()
    return await _out(db, t)


@router.get("/debtors")
async def debtors(db: DB, actor: Actor = require("payments", "view"), branch_id: int | None = None) -> dict:
    """Students whose balance is below zero: the debt, since when, the last payment and how the work on it goes."""
    allowed = actor.branches_for("payments", "view")
    if branch_id is not None:
        actor.ensure_branch("payments", "view", branch_id)
        allowed = {branch_id}
    names = dict((await db.execute(select(Branch.id, Branch.name))).all())
    rows = []
    for s in await db.scalars(_debtors(allowed).order_by(Student.lessons_left, Student.full_name)):
        since = await debt_since(db, s.id)
        paid = await db.scalar(select(func.max(Payment.paid_at)).where(Payment.student_id == s.id))
        task = await _open_task(db, s.id)
        x = (task.extra or {}) if task else {}
        rows.append({"student_id": s.id, "name": s.full_name, "phone": s.phone, "branch_id": s.branch_id, "branch": names.get(s.branch_id),
                     "status": s.status, "lessons": -s.lessons_left, "since": since, "days": (now() - since).days if since else None,
                     "last_payment_at": paid, "task_id": task.id if task else None, "result": x.get("result"),
                     "promise_date": x.get("promise_date"), "tries": x.get("tries") or 0})
    by_branch: dict = {}
    for r in rows:
        b = by_branch.setdefault(r["branch_id"], {"branch_id": r["branch_id"], "branch": r["branch"], "count": 0, "lessons": 0})
        b["count"] += 1
        b["lessons"] += r["lessons"]
    return {"items": rows, "count": len(rows), "lessons": sum(r["lessons"] for r in rows), "branches": list(by_branch.values())}
