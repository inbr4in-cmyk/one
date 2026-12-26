"""Support lessons through a task (owner, 10.12.2026).

A teacher asks for a support lesson with a task: the students (one or several) and the reason. The task goes to the
branch admins. An admin either sets the lesson (day, time, teacher, room: the lesson appears in the timetable and the
task goes to that teacher) or declines with a reason. After the lesson the teacher marks who came, writes the topic
and what was done, and that closes the task. The methodist sees all such tasks. A support lesson is made in no other
way; it is paid by its length, as before."""
from datetime import datetime, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.schemas import In
from app.models import Lesson, LessonStudent, Room, Student, Task, TaskAssignee, TaskComment, User
from app.models.learning import LessonStatus
from app.models.work import TaskStatus
from app.modules.academics import schedule as sched
from app.modules.students.scope import get_student_scoped
from app.services import retention
from app.services.clock import local, now
from app.services.messaging import notify_user

router = APIRouter(tags=["tasks"])
KIND = "support"


def lesson_ids(t: Task) -> list[int]:
    """Every lesson set for the request (owner, 11.12.2026: the admin may set several); older tasks hold one in the link."""
    x = t.extra or {}
    ids = [int(i) for i in x.get("lesson_ids") or []]
    if not ids and t.link_type == "lesson" and t.link_id:
        ids = [t.link_id]
    return ids


def reported(t: Task) -> set[int]:
    x = t.extra or {}
    got = {int(i) for i in x.get("reported") or []}
    if x.get("stage") == "done" and not x.get("lesson_ids") and t.link_id:
        got.add(t.link_id)  # a one-lesson task closed before several lessons were possible
    return got


async def _lesson_view(db, lesson: Lesson, done: set[int]) -> dict:
    teacher = await db.get(User, lesson.actual_teacher_id or lesson.teacher_id)
    room = await db.get(Room, lesson.room_id)
    return {"id": lesson.id, "starts_at": lesson.starts_at, "ends_at": lesson.ends_at,
            "minutes": int((lesson.ends_at - lesson.starts_at).total_seconds() // 60),
            "teacher_id": teacher.id if teacher else None, "teacher": teacher.full_name if teacher else None,
            "room": room.name if room else None, "topic": lesson.topic,
            "marked": lesson.attendance_marked_at is not None, "cancelled": lesson.status == LessonStatus.CANCELLED,
            "reported": lesson.id in done}


async def view(db, t: Task) -> dict:
    """What the task page shows: the students, the stage and the lessons the admin set."""
    x = t.extra or {}
    ids = [int(i) for i in x.get("student_ids") or []]
    names = dict((await db.execute(select(Student.id, Student.full_name).where(Student.id.in_(ids)))).all()) if ids else {}
    done = reported(t)
    lessons = []
    for lid in lesson_ids(t):
        if lesson := await db.get(Lesson, lid):
            lessons.append(await _lesson_view(db, lesson, done))
    lessons.sort(key=lambda r: r["starts_at"])
    return {"stage": x.get("stage") or "request", "students": [{"id": i, "full_name": names.get(i) or f"№{i}"} for i in ids],
            "lesson": lessons[0] if lessons else None, "lessons": lessons}


async def _task(db: DB, actor: Actor, task_id: int) -> Task:
    from app.modules.work.router import _out, _seen  # noqa: F401

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    return t


def _decides(actor: Actor, t: Task) -> None:
    """The branch admin (who may delete students in that branch) sets or declines the lesson."""
    if not actor.can("students", "archive"):
        raise forbidden("Урок назначает админ филиала")
    actor.ensure_branch("students", "archive", t.branch_id)


async def _assign(db: DB, t: Task, ids: set[int]) -> None:
    await db.execute(delete(TaskAssignee).where(TaskAssignee.task_id == t.id))
    for uid in ids:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))


class RequestIn(In):
    student_ids: list[int] = Field(min_length=1, max_length=8)
    reason: str = Field(min_length=5, max_length=4000)


@router.post("/tasks/support", status_code=201)
async def ask(body: RequestIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.work.router import _out

    if not actor.is_staff:
        raise forbidden()
    students = [await get_student_scoped(db, actor, sid) for sid in dict.fromkeys(body.student_ids)]
    branches = {s.branch_id for s in students}
    if len(branches) != 1:
        raise bad_request("Ученики должны быть из одного филиала")
    branch = branches.pop()
    title = ("Support-урок: " + ", ".join(s.full_name for s in students))[:255]
    t = Task(title=title, description=body.reason.strip(), creator_id=actor.id, branch_id=branch, priority="normal",
             status=TaskStatus.NEW, auto_kind=KIND, extra={"student_ids": [s.id for s in students], "stage": "request"})
    db.add(t)
    await db.flush()
    for uid in set(await retention.branch_admins(db, branch)):
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        if uid != actor.id:
            await notify_user(db, uid, "task", f"Заявка на support-урок: {actor.user.full_name}", body=title[:200], link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="task.support_ask", entity="task", entity_id=t.id, branch_id=branch, ip=actor.ip)
    await db.commit()
    return await _out(db, t)


class ScheduleIn(In):
    teacher_id: int
    room_id: int
    starts_at: datetime
    ends_at: datetime


@router.post("/tasks/{task_id}/support/schedule")
async def schedule(task_id: int, body: ScheduleIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.academics.router import _check_teacher
    from app.modules.work.router import _out

    t = await _task(db, actor, task_id)
    _decides(actor, t)
    if (t.extra or {}).get("stage") not in ("request", "scheduled") or t.status in (TaskStatus.DONE, TaskStatus.CANCELLED):
        raise bad_request("Заявка уже закрыта")
    had = lesson_ids(t)
    if len(had) >= 12:
        raise bad_request("По одной заявке не больше 12 уроков")
    minutes = (body.ends_at - body.starts_at).total_seconds() / 60
    if minutes < 30 or minutes > 240:
        raise bad_request("Урок длится от 30 минут до 4 часов")
    if body.starts_at < now() - timedelta(days=1):
        raise bad_request("Время урока уже прошло")
    room = await db.get(Room, body.room_id)
    if room is None or room.branch_id != t.branch_id or room.archived_at is not None:
        raise bad_request("Кабинет не найден в этом филиале")
    teacher = await _check_teacher(db, body.teacher_id, room.branch_id)
    if c := await sched.conflicts(db, room_id=room.id, teacher_id=teacher.id, starts_at=body.starts_at, ends_at=body.ends_at):
        raise conflict(c[0])
    lesson = Lesson(branch_id=room.branch_id, teacher_id=teacher.id, room_id=room.id, starts_at=body.starts_at,
                    ends_at=body.ends_at, is_support=True)
    db.add(lesson)
    try:
        await db.flush()
    except IntegrityError:
        raise conflict("Кабинет или учитель заняты в это время") from None
    for sid in (t.extra or {}).get("student_ids") or []:
        db.add(LessonStudent(lesson_id=lesson.id, student_id=int(sid)))
    when = f"{local(lesson.starts_at):%d.%m %H:%M}–{local(lesson.ends_at):%H:%M}"
    if not had:
        t.link_type, t.link_id = "lesson", lesson.id
    t.extra = {**(t.extra or {}), "stage": "scheduled", "teacher_id": teacher.id, "lesson_ids": [*had, lesson.id]}
    t.status, t.due_at = TaskStatus.IN_PROGRESS, max(lesson.ends_at + timedelta(days=1), t.due_at or lesson.ends_at)
    teachers = {teacher.id}
    for lid in had:
        if (old := await db.get(Lesson, lid)) and old.status != LessonStatus.CANCELLED and old.id not in reported(t):
            teachers.add(old.actual_teacher_id or old.teacher_id)
    await _assign(db, t, teachers)
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=f"Урок назначен: {when}, {teacher.full_name}, {room.name}"))
    for uid in {teacher.id, t.creator_id} - {actor.id}:
        await notify_user(db, uid, "task", f"Support-урок назначен: {when}", body=t.title[:200], link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="task.support_schedule", entity="task", entity_id=t.id, branch_id=t.branch_id,
                      ip=actor.ip, after={"lesson_id": lesson.id, "teacher_id": teacher.id})
    await db.commit()
    return await _out(db, t)


class DeclineIn(In):
    reason: str = Field(min_length=3, max_length=2000)


@router.post("/tasks/{task_id}/support/decline")
async def decline(task_id: int, body: DeclineIn, db: DB, actor: Actor = require("tasks", "view")):
    from app.modules.work.router import _out

    t = await _task(db, actor, task_id)
    _decides(actor, t)
    if (t.extra or {}).get("stage") != "request" or t.status != TaskStatus.NEW:
        raise bad_request("Отклонить можно только новую заявку")
    t.extra = {**(t.extra or {}), "stage": "declined"}
    t.status = TaskStatus.CANCELLED
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=f"Отклонено: {body.reason.strip()}"))
    if t.creator_id != actor.id:
        await notify_user(db, t.creator_id, "task", "Заявка на support-урок отклонена", body=body.reason.strip()[:200], link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="task.support_decline", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip)
    await db.commit()
    return await _out(db, t)


class ReportIn(In):
    lesson_id: int | None = None
    topic: str = Field(min_length=3, max_length=255)
    text: str = Field(min_length=5, max_length=3500)


@router.post("/tasks/{task_id}/support/report")
async def report(task_id: int, body: ReportIn, db: DB, actor: Actor = require("tasks", "view")):
    """The teacher's report after a lesson: the topic and what was done. The report on the last lesson closes the task."""
    from app.modules.work.router import _out

    t = await _task(db, actor, task_id)
    ids, done = lesson_ids(t), reported(t)
    if (t.extra or {}).get("stage") != "scheduled" or not ids:
        raise bad_request("Урок по этой заявке ещё не назначен или задача уже закрыта")
    lessons = [x for x in [await db.get(Lesson, i) for i in ids] if x is not None]
    admin = actor.can("students", "archive")
    todo = sorted((x for x in lessons if x.id not in done and x.status != LessonStatus.CANCELLED), key=lambda x: x.starts_at)
    if body.lesson_id is not None:
        lesson = next((x for x in lessons if x.id == body.lesson_id), None)
        if lesson is None:
            raise bad_request("Этот урок не из заявки")
        if lesson.id in done:
            raise bad_request("Отчёт по этому уроку уже написан")
    else:
        lesson = next((x for x in todo if admin or actor.id in (x.teacher_id, x.actual_teacher_id)), None) or (todo[0] if todo else lessons[0])
    if actor.id not in (lesson.teacher_id, lesson.actual_teacher_id) and not admin:
        raise forbidden("Отчёт пишет учитель, который провёл урок")
    if lesson.status == LessonStatus.CANCELLED:
        raise bad_request("Урок отменён. Попросите админа назначить новое время")
    if lesson.attendance_marked_at is None:
        raise bad_request("Сначала отметьте в уроке, кто пришёл")
    lesson.topic = body.topic.strip()
    done.add(lesson.id)
    left = [x for x in todo if x.id not in done]
    t.extra = {**(t.extra or {}), "lesson_ids": ids, "reported": sorted(done), "stage": "scheduled" if left else "done"}
    day = f" ({local(lesson.starts_at):%d.%m})" if len(ids) > 1 else ""
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=f"Результат{day}: тема «{body.topic.strip()}». {body.text.strip()}"[:4000]))
    if not left:
        t.status, t.done_at = TaskStatus.DONE, now()
    for uid in {t.creator_id, *await retention.methodists(db, t.branch_id)} - {actor.id}:
        await notify_user(db, uid, "task", f"Support-урок проведён: {body.topic.strip()[:120]}", body=t.title[:200], link=f"/tasks/{t.id}")
    await write_audit(db, actor_id=actor.id, action="task.support_report", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip,
                      after={"lesson_id": lesson.id})
    await db.commit()
    return await _out(db, t)
