"""Cancelling or moving a lesson by a teacher goes through the branch admin (owner, 22.12.2026).

The teacher writes the reason (and for a move the new time and room); the branch admins get a task at once. Only after
an admin approves it the lesson is cancelled or moved in the timetable and the group is told. A decline needs a reason.
The methodist sees all of it: he gets each request and each decision, also when an admin cancels or moves a lesson
himself, and he sees these tasks of his branches."""
from datetime import datetime, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict, not_found
from app.core.schemas import In
from app.models import Group, Lesson, Room, Task, TaskAssignee, TaskComment, User
from app.models.learning import LessonStatus
from app.models.work import TaskStatus
from app.services import retention
from app.services.clock import local, now
from app.services.messaging import notify_user

router = APIRouter(tags=["tasks"])
KIND = "lesson_change"
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)


def _when(at: datetime) -> str:
    return f"{local(at):%d.%m %H:%M}"


async def _name(db, lesson: Lesson) -> str:
    g = await db.get(Group, lesson.group_id) if lesson.group_id else None
    return f"{g.name if g else 'Урок'} {_when(lesson.starts_at)}"


async def tell_methodists(db, lesson: Lesson, text: str, actor_id: int, link: str | None = None) -> None:
    """Every cancel and move of the branch reaches its methodist (the owner when the school has none)."""
    title = f"{await _name(db, lesson)}: {text}"
    for uid in await retention.methodists(db, lesson.branch_id):
        if uid != actor_id:
            await notify_user(db, uid, "task", title, link=link or "/schedule")


async def view(db, t: Task) -> dict:
    x = t.extra or {}
    lesson = await db.get(Lesson, t.link_id) if t.link_id else None
    room = await db.get(Room, x["room_id"]) if x.get("room_id") else None
    who = await db.get(User, x["asked_by"]) if x.get("asked_by") else None
    return {"action": x.get("action"), "reason": x.get("reason"), "starts_at": x.get("starts_at"), "ends_at": x.get("ends_at"),
            "room_id": x.get("room_id"), "room": room.name if room else None, "asked_by": who.full_name if who else None,
            "lesson_id": t.link_id, "lesson_starts_at": lesson.starts_at if lesson else None,
            "lesson_status": lesson.status if lesson else None, "decision": x.get("decision"), "admin_text": x.get("admin_text"),
            "new_lesson_id": x.get("new_lesson_id")}


def _open_for(lesson_id: int):
    return select(Task).where(Task.auto_kind == KIND, Task.link_type == "lesson", Task.link_id == lesson_id,
                              Task.status.in_(OPEN), Task.archived_at.is_(None))


async def _check_move(db, lesson: Lesson, starts_at: datetime, ends_at: datetime, room_id: int | None) -> int | None:
    from app.modules.academics import schedule as sched
    from app.modules.academics.router import _check_move_time

    _check_move_time(lesson, starts_at, ends_at)
    if room_id and room_id != lesson.room_id:
        room = await db.get(Room, room_id)
        if room is None or room.branch_id != lesson.branch_id:
            raise not_found("Кабинет")
    room_id = room_id or lesson.room_id
    teacher = lesson.actual_teacher_id or lesson.teacher_id
    if c := await sched.conflicts(db, room_id=room_id, teacher_id=teacher, starts_at=starts_at, ends_at=ends_at, exclude_id=lesson.id):
        raise conflict(c[0])
    return room_id


class RequestIn(In):
    action: str = Field(pattern="^(cancel|move)$")
    reason: str = Field(min_length=3, max_length=255)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    room_id: int | None = Field(default=None, ge=1)


async def small(db, lesson: Lesson) -> bool:
    """Owner, 23.12.2026: a teacher may ask to cancel or move only an individual, duo or trio lesson (a group of up to 3)."""
    from sqlalchemy import func

    from app.models import GroupMember

    if not lesson.group_id:
        return not lesson.is_support
    g = await db.get(Group, lesson.group_id)
    if g is None or g.kind in ("individual", "duo"):
        return g is not None
    if g.kind != "group":
        return False
    n = await db.scalar(select(func.count()).select_from(GroupMember).where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None)))
    return (n or 0) <= 3


@router.get("/lessons/{lesson_id}/change-request")
async def current(lesson_id: int, db: DB, actor: Actor = require("schedule", "view")) -> dict:
    from app.modules.academics.router import _get_lesson
    from app.modules.work.router import _out

    lesson = await _get_lesson(db, actor, lesson_id)
    t = await db.scalar(_open_for(lesson.id))
    return {"request": (await _out(db, t)).model_dump() if t else None, "can_ask": await small(db, lesson)}


@router.post("/lessons/{lesson_id}/change-request", status_code=201)
async def ask(lesson_id: int, body: RequestIn, db: DB, actor: Actor = require("schedule", "view")) -> dict:
    """The teacher asks to cancel or move a lesson; the timetable stays as it is until the admin approves."""
    from app.modules.academics.router import _get_lesson
    from app.modules.work.router import _out

    lesson = await db.scalar(select(Lesson).where(Lesson.id == (await _get_lesson(db, actor, lesson_id)).id).with_for_update())
    reason = body.reason.strip()
    if not await small(db, lesson):
        raise bad_request("Учитель просит отмену или перенос только индивидуального, дуо или трио урока")
    if len(reason) < 3:
        raise bad_request("Напишите причину")
    if await db.scalar(_open_for(lesson.id)):
        raise conflict("Запрос по этому уроку уже отправлен администратору")
    x = {"action": body.action, "reason": reason, "asked_by": actor.id, "state": "asked"}
    name = await _name(db, lesson)
    if body.action == "cancel":
        if lesson.status != LessonStatus.PLANNED:
            raise bad_request("Отменить можно только запланированный урок")
        title, text = f"Отмена урока: {name}", f"Причина: {reason}"
    else:
        if lesson.status == LessonStatus.CANCELLED:
            raise bad_request("Урок отменён")
        if body.starts_at is None or body.ends_at is None:
            raise bad_request("Укажите новое время")
        room_id = await _check_move(db, lesson, body.starts_at, body.ends_at, body.room_id)
        room = await db.get(Room, room_id) if room_id else None
        x.update(starts_at=body.starts_at.isoformat(), ends_at=body.ends_at.isoformat(), room_id=room_id)
        title = f"Перенос урока: {name} → {_when(body.starts_at)}"
        text = f"Новое время: {local(body.starts_at):%d.%m.%Y %H:%M}–{local(body.ends_at):%H:%M}" + (
            f", {room.name}" if room else "") + f". Причина: {reason}"
    due = lesson.starts_at if lesson.starts_at > now() + timedelta(hours=1) else now() + timedelta(hours=4)
    t = Task(title=title[:255], description=f"{actor.user.full_name}. {text}", creator_id=actor.id, branch_id=lesson.branch_id,
             priority="high", status=TaskStatus.NEW, due_at=due, link_type="lesson", link_id=lesson.id, auto_kind=KIND, extra=x)
    db.add(t)
    await db.flush()
    for uid in await retention.branch_admins(db, lesson.branch_id):
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", f"Новая задача: {t.title}"[:255], body=text, link=f"/tasks/{t.id}")
    await tell_methodists(db, lesson, ("просят отменить" if body.action == "cancel" else "просят перенести") + f". {reason}",
                          actor.id, link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="lesson.change_request", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=actor.ip, after={k: v for k, v in x.items() if k != "state"})
    await db.commit()
    return {"request": (await _out(db, t)).model_dump()}


class ResultIn(In):
    approve: bool
    text: str | None = Field(default=None, max_length=1000)
    starts_at: datetime | None = None  # the admin may correct the time or the room of a move while approving it
    ends_at: datetime | None = None
    room_id: int | None = Field(default=None, ge=1)


@router.post("/tasks/{task_id}/lesson-change-result")
async def result(task_id: int, body: ResultIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.academics.router import do_cancel, do_move
    from app.modules.work.router import _out, _seen

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    if t.status not in OPEN:
        raise bad_request("Запрос уже рассмотрен")
    if not actor.is_owner and actor.id not in await retention.branch_admins(db, t.branch_id):
        raise bad_request("Отмену и перенос утверждает администратор филиала")
    lesson = await db.scalar(select(Lesson).where(Lesson.id == t.link_id).with_for_update())
    if lesson is None:
        raise not_found("Урок")
    x = dict(t.extra or {})
    text = (body.text or "").strip()
    name = await _name(db, lesson)
    if body.approve:
        if x.get("action") == "cancel":
            await do_cancel(db, lesson, x["reason"], actor.id, actor.ip)
            line = "Отмена утверждена"
            told = f"{name}: отмена утверждена"
        else:
            starts = body.starts_at or datetime.fromisoformat(x["starts_at"])
            ends = body.ends_at or datetime.fromisoformat(x["ends_at"])
            new = await do_move(db, lesson, starts, ends, body.room_id or x.get("room_id"), x["reason"], actor.id, actor.ip)
            x.update(new_lesson_id=new.id, starts_at=starts.isoformat(), ends_at=ends.isoformat(), room_id=new.room_id)
            line = f"Перенос утверждён: {local(starts):%d.%m.%Y %H:%M}"
            told = f"{name}: перенос на {_when(starts)} утверждён"
        x["decision"] = "approved"
    else:
        if len(text) < 3:
            raise bad_request("Напишите, почему отказано")
        x["decision"] = "declined"
        line = "Отказано"
        told = f"{name}: {'отмена' if x.get('action') == 'cancel' else 'перенос'} не утверждён(а). {text}"
    x["admin_text"] = text or None
    t.extra, t.status, t.done_at = x, TaskStatus.DONE, now()
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=(line + (f". {text}" if text else ""))[:4000]))
    asked = x.get("asked_by")
    if asked and asked != actor.id and await db.get(User, asked):
        await notify_user(db, asked, "task", told[:255], link=f"/tasks/{t.id}")
    await tell_methodists(db, lesson, line + (f". {text}" if text else ""), actor.id, link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="task.lesson_change_result", entity="task", entity_id=t.id, branch_id=t.branch_id,
                      ip=actor.ip, after={"approve": body.approve, "new_lesson_id": x.get("new_lesson_id")})
    await db.commit()
    return await _out(db, t)
