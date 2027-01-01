"""After a trial lesson (owner, 11.12.2026).

When the teacher marks that the trial pupil came, a task «Итог пробного» is made for that teacher. He picks the level
that suits the pupil, writes it up in detail and sends it: the task goes to the branch admins, who decide which group
the pupil goes to and close the task with that decision. Both texts are kept in the lead's history."""
from datetime import timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import delete, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.schemas import In
from app.models import Lead, LeadEvent, Lesson, Level, Task, TaskAssignee, TaskComment, User
from app.models.work import TaskStatus
from app.services import retention
from app.services.clock import now
from app.services.messaging import notify_user

router = APIRouter(tags=["tasks"])
KIND = "trial_level"


async def open_for(db, lead: Lead, lesson: Lesson, actor_id: int) -> Task | None:
    """Once per lead and trial lesson, however many times the attendance is marked again."""
    teacher_id = lesson.actual_teacher_id or lesson.teacher_id
    if not teacher_id:
        return None
    for old in await db.scalars(select(Task).where(Task.auto_kind == KIND, Task.archived_at.is_(None))
                                .where(Task.extra["lead_id"].as_integer() == lead.id)):
        if (old.extra or {}).get("lesson_id") == lesson.id:
            return None
    t = Task(title=f"Итог пробного: {lead.full_name}"[:255], description="Какой уровень подходит ученику. Напишите подробно и отправьте админу филиала.",
             creator_id=actor_id, branch_id=lesson.branch_id, priority="high", status=TaskStatus.NEW, auto_kind=KIND,
             due_at=now() + timedelta(days=1), extra={"lead_id": lead.id, "lesson_id": lesson.id, "teacher_id": teacher_id, "stage": "teacher"})
    db.add(t)
    await db.flush()
    db.add(TaskAssignee(task_id=t.id, user_id=teacher_id))
    await notify_user(db, teacher_id, "task", t.title, body="Напишите, какой уровень подходит ученику", link=f"/tasks/{t.id}")
    return t


async def view(db, t: Task) -> dict:
    x = t.extra or {}
    lead = await db.get(Lead, x.get("lead_id")) if x.get("lead_id") else None
    lesson = await db.get(Lesson, x.get("lesson_id")) if x.get("lesson_id") else None
    teacher = await db.get(User, x.get("teacher_id")) if x.get("teacher_id") else None
    level = await db.get(Level, x.get("level_id")) if x.get("level_id") else None
    return {"stage": x.get("stage") or "teacher", "lead_id": lead.id if lead else None, "lead": lead.full_name if lead else None,
            "lesson_at": lesson.starts_at if lesson else None, "teacher_id": teacher.id if teacher else None,
            "teacher": teacher.full_name if teacher else None, "level_id": level.id if level else None,
            "level": level.name if level else None, "text": x.get("text")}


class SendIn(In):
    level_id: int | None = None
    text: str = Field(min_length=10, max_length=4000)


@router.post("/tasks/{task_id}/trial-level")
async def send(task_id: int, body: SendIn, db: DB, actor: Actor = require("tasks", "view")):
    """The teacher's verdict: the level and the details. The task goes on to the branch admins."""
    from app.modules.work.router import _out, _seen

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    x = dict(t.extra or {})
    if x.get("stage") != "teacher" or t.status in (TaskStatus.DONE, TaskStatus.CANCELLED):
        raise bad_request("Итог пробного уже отправлен")
    mine = await db.scalar(select(TaskAssignee.id).where(TaskAssignee.task_id == t.id, TaskAssignee.user_id == actor.id))
    if not mine and not actor.can("students", "archive"):
        raise forbidden("Итог пишет учитель, который вёл пробный урок")
    level = await db.get(Level, body.level_id) if body.level_id else None
    if body.level_id and level is None:
        raise bad_request("Уровень не найден")
    await submit(db, t, actor.id, level, body.text)
    await write_audit(db, actor_id=actor.id, action="task.trial_level", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip)
    await db.commit()
    return await _out(db, t)


async def submit(db, t: Task, actor_id: int, level: Level | None, text: str) -> None:
    """The verdict goes into the task, the lead's history, and the task moves on to the branch admins."""
    text = text.strip()
    x = dict(t.extra or {})
    line = (f"уровень {level.name}. " if level else "") + text
    x.update(stage="admin", level_id=level.id if level else None, text=text, sent_by=actor_id)
    t.extra = x
    t.status, t.due_at = TaskStatus.IN_PROGRESS, now() + timedelta(days=1)
    t.title = f"Определить группу: {(t.title.split(': ', 1) + [''])[1] or t.title}"[:255]
    db.add(TaskComment(task_id=t.id, author_id=actor_id, at=now(), text=f"Итог пробного: {line}"[:4000]))
    lead = await db.get(Lead, x.get("lead_id")) if x.get("lead_id") else None
    if lead is not None:
        if level and not lead.level_id:
            lead.level_id = level.id
        db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", actor_id=actor_id, meta={"trial_level": True, "task_id": t.id},
                         text=f"Итог пробного от учителя: {line}"[:4000]))
        if lead.assignee_id and lead.assignee_id != actor_id:
            await notify_user(db, lead.assignee_id, "lead", f"Итог пробного: {lead.full_name}", body=line[:200], link=f"/crm/leads/{lead.id}")
    admins = set(await retention.branch_admins(db, t.branch_id))
    if admins:
        await db.execute(delete(TaskAssignee).where(TaskAssignee.task_id == t.id))
        for uid in admins:
            db.add(TaskAssignee(task_id=t.id, user_id=uid))
            if uid != actor_id:
                await notify_user(db, uid, "task", t.title, body=line[:200], link=f"/tasks/{t.id}")


async def for_lesson(db, lead_id: int, lesson_id: int) -> Task | None:
    for t in await db.scalars(select(Task).where(Task.auto_kind == KIND, Task.archived_at.is_(None))
                              .where(Task.extra["lead_id"].as_integer() == lead_id)):
        if (t.extra or {}).get("lesson_id") == lesson_id:
            return t
    return None


async def closed(db, t: Task, actor_id: int, result: str) -> None:
    """The admin's decision is kept in the lead's history too."""
    lead_id = (t.extra or {}).get("lead_id")
    if lead_id and await db.get(Lead, lead_id):
        db.add(LeadEvent(lead_id=lead_id, at=now(), kind="note", actor_id=actor_id, meta={"trial_level": True, "task_id": t.id},
                         text=f"Решение после пробного: {result}"[:4000]))
