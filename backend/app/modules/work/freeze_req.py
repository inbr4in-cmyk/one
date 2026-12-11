"""A freeze asked from the cabinet (owner, 11.12.2026).

The student or his parent asks in the app: from which day, until which day, why. The admins of the branch get a task
«Заявка на заморозку»; one of them agrees (the freeze is made by the usual rules, the dates may be corrected) or
declines with a reason. The person who asked is told the decision. One open request per student."""
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, conflict, not_found
from app.core.schemas import In
from app.models import Student, Task, TaskAssignee, TaskComment, User
from app.models.learning import StudentStatus
from app.models.work import TaskStatus
from app.modules.portal.access import portal_student
from app.modules.students.schemas import FreezeIn
from app.services import retention
from app.services.clock import now, today
from app.services.messaging import notify_user
from app.services.values import setting

router = APIRouter(tags=["tasks"])
KIND = "freeze_request"
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)


def _last(student_id: int):
    return select(Task).where(Task.auto_kind == KIND, Task.link_type == "student", Task.link_id == student_id,
                              Task.archived_at.is_(None)).order_by(Task.id.desc()).limit(1)


def _state(t: Task | None) -> dict | None:
    if t is None:
        return None
    x = t.extra or {}
    return {"id": t.id, "status": x.get("decision") or "pending", "starts_on": x.get("starts_on"), "ends_on": x.get("ends_on"),
            "reason": x.get("reason"), "answer": x.get("answer"), "asked_at": t.created_at, "decided_at": t.done_at}


async def view(db, t: Task) -> dict:
    s = await db.get(Student, t.link_id) if t.link_id else None
    return {**(_state(t) or {}), "student_id": s.id if s else None, "student": s.full_name if s else None,
            "student_status": s.status if s else None, "max_days": int(await setting(db, "freeze_max_days") or 31)}


class AskIn(In):
    starts_on: date
    ends_on: date
    reason: str = Field(min_length=3, max_length=255)


@router.get("/portal/students/{student_id}/freeze-request")
async def my_request(student_id: int, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    return {"request": _state(await db.scalar(_last(s.id))), "max_days": int(await setting(db, "freeze_max_days") or 31),
            "can_ask": s.status in StudentStatus.FREEZABLE}


@router.post("/portal/students/{student_id}/freeze-request", status_code=201)
async def ask(student_id: int, body: AskIn, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    max_days = int(await setting(db, "freeze_max_days") or 31)
    if body.starts_on < today() or body.starts_on > today() + timedelta(days=60):
        raise bad_request("Начало заморозки: от сегодня до 60 дней вперёд")
    if body.ends_on <= body.starts_on:
        raise bad_request("Дата окончания должна быть позже начала")
    if (body.ends_on - body.starts_on).days > max_days:
        raise bad_request(f"Заморозка не дольше {max_days} дней")
    if s.status not in StudentStatus.FREEZABLE:
        raise bad_request("Сейчас заморозку оформить нельзя")
    last = await db.scalar(_last(s.id).with_for_update())
    if last is not None and last.status in OPEN:
        raise conflict("Заявка уже отправлена, дождитесь ответа администратора")
    who = await retention.branch_admins(db, s.branch_id)
    if not who:
        raise bad_request("В филиале нет администратора, напишите в чат школы")
    t = Task(title=f"Заявка на заморозку: {s.full_name}"[:255], creator_id=actor.id, branch_id=s.branch_id, priority="high",
             status=TaskStatus.NEW, due_at=now() + timedelta(days=1), link_type="student", link_id=s.id, auto_kind=KIND,
             extra={"student_id": s.id, "asked_by": actor.id, "starts_on": body.starts_on.isoformat(), "ends_on": body.ends_on.isoformat(),
                    "reason": body.reason.strip()},
             description=f"{actor.user.full_name} просит заморозку с {body.starts_on:%d.%m.%Y} до {body.ends_on:%d.%m.%Y}. "
                         f"Причина: {body.reason.strip()}")
    db.add(t)
    await db.flush()
    for uid in who:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", f"Новая задача: {t.title}", link=f"/tasks/{t.id}")
    await db.commit()
    return {"request": _state(t)}


class DecideIn(In):
    approve: bool
    starts_on: date | None = None
    ends_on: date | None = None
    text: str | None = Field(default=None, max_length=1000)


@router.post("/tasks/{task_id}/freeze-result")
async def decide(task_id: int, body: DecideIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.students.router import apply_freeze
    from app.modules.work.router import _out, _seen

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    if t.status not in OPEN:
        raise bad_request("Заявка уже рассмотрена")
    if not actor.is_owner and actor.id not in await retention.branch_admins(db, t.branch_id):
        raise bad_request("Решение принимает администратор филиала")
    x = dict(t.extra or {})
    text = (body.text or "").strip()
    s = await db.scalar(select(Student).where(Student.id == t.link_id).with_for_update())
    if s is None:
        raise not_found("Ученик")
    if body.approve:
        f = FreezeIn(starts_on=body.starts_on or date.fromisoformat(x["starts_on"]), ends_on=body.ends_on or date.fromisoformat(x["ends_on"]),
                     reason=("По заявке из кабинета: " + (x.get("reason") or ""))[:255])
        await apply_freeze(db, s, f, actor.id, actor.ip, actor.is_owner)
        x.update(decision="approved", starts_on=f.starts_on.isoformat(), ends_on=f.ends_on.isoformat())
        line = f"Заморозка оформлена с {f.starts_on:%d.%m.%Y} до {f.ends_on:%d.%m.%Y}"
        title, note = "Заморозка одобрена", f"С {f.starts_on:%d.%m.%Y} до {f.ends_on:%d.%m.%Y}." + (f" {text}" if text else "")
    else:
        if len(text) < 5:
            raise bad_request("Напишите причину отказа")
        x["decision"] = "declined"
        line, title, note = "Отказано", "В заморозке отказано", text
    x["answer"] = text or None
    t.extra, t.status, t.done_at = x, TaskStatus.DONE, now()
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=(line + (f". {text}" if text else ""))[:4000]))
    asked = x.get("asked_by")
    if asked and await db.get(User, asked):
        await notify_user(db, asked, "freeze", title, body=note, link="/portal/freeze")
    await write_audit(db, actor_id=actor.id, action="task.freeze_result", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip,
                      after={"approved": body.approve, "student_id": s.id})
    await db.commit()
    return await _out(db, t)
