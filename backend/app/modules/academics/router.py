from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select, true
from sqlalchemy.exc import IntegrityError

from app.core.audit import snapshot, write_audit
from app.core.deps import DB, Actor, require_staff, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.permissions import NETWORK, OWN
from app.core.schemas import In, ORM
from app.models import (
    Accrual,
    Attendance,
    Group,
    GroupMember,
    Homework,
    HomeworkSubmission,
    Lead,
    Level,
    UserBranch,
    Lesson,
    PlanItem,
    LessonRating,
    LessonStudent,
    Room,
    ScheduleRule,
    Student,
    User,
)
from app.models.identity import UserKind
from app.models.learning import AttendanceStatus, LessonStatus, StudentStatus
from app.modules.academics import schedule as sched
from app.modules.students.router import is_frozen_on
from app.modules.students.scope import get_student_scoped
from app.services import balance as bal
from app.services import absences, chats, crm, plan, retention
from app.services.clock import at_local, end_of_local_day, local, now, today
from app.services.coins import award_auto
from app.services.messaging import notify_guardians
from app.services.payroll import accrue_lesson, period_locked
from app.services.values import setting

router = APIRouter(tags=["academics"])


# ---------- groups ----------
class GroupIn(In):
    name: str = Field(min_length=1, max_length=120)
    branch_id: int
    level_id: int | None = None
    teacher_id: int
    room_id: int | None = None
    capacity: int = Field(default=12, ge=1, le=100)
    starts_on: date | None = None
    status: str = Field(default="active", pattern="^(recruiting|active|finished)$")
    # group | duo (2 students) | individual (1 student) | club (open lesson: a teacher on a schedule, no students)
    kind: str = Field(default="group", pattern="^(group|duo|individual|club)$")

    @model_validator(mode="after")
    def _level(self):
        if self.kind == "club":
            self.level_id = None
        elif not self.level_id:
            raise ValueError("Укажите уровень")
        return self


BACKDATE_DAYS = 31  # how far back a schedule or a membership may be dated when it is entered later
AHEAD_DAYS = 60  # «в группе с» in the future
KIND_CAPACITY = {"individual": 1, "duo": 2}


class GroupOut(ORM):
    id: int
    name: str
    branch_id: int
    level_id: int | None
    teacher_id: int
    room_id: int | None
    capacity: int
    starts_on: date | None
    status: str
    kind: str = "group"
    chat_id: int | None
    members: int = 0
    teacher_name: str | None = None
    schedule: list[dict] = []
    old_schedule: list[dict] = []


def group_filter(actor: Actor, action: str = "view"):
    scope = actor.scope("students", action) if actor.can("students", action) else actor.scope("schedule", "view")
    if scope == NETWORK:
        return true()
    if scope == OWN:
        return Group.teacher_id == actor.id
    return Group.branch_id.in_(actor.branch_ids or {-1})


async def _group_out(db: DB, g: Group) -> GroupOut:
    o = GroupOut.model_validate(g)
    o.members = await db.scalar(select(func.count()).select_from(GroupMember).where(GroupMember.group_id == g.id,
                                                                                      GroupMember.left_on.is_(None)))
    t = await db.get(User, g.teacher_id)
    o.teacher_name = t.full_name if t else None
    d = today()
    for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id).order_by(ScheduleRule.valid_from, ScheduleRule.id)):
        row = {"id": r.id, "weekdays": r.weekdays, "start": r.start_time.strftime("%H:%M"), "end": r.end_time.strftime("%H:%M"),
               "room_id": r.room_id, "valid_from": r.valid_from.isoformat(), "valid_to": r.valid_to.isoformat() if r.valid_to else None}
        # A schedule that has ended (or was replaced) stays on the group's page as «старое».
        if r.archived_at is not None or (r.valid_to is not None and r.valid_to < d):
            o.old_schedule.append(row)
        else:
            o.schedule.append(row)
    o.old_schedule = o.old_schedule[-5:]
    return o


async def _get_group(db: DB, actor: Actor, group_id: int, action: str = "view") -> Group:
    g = await db.scalar(select(Group).where(Group.id == group_id, group_filter(actor, action)))
    if g is None:
        raise not_found("Группа")
    return g


async def _check_teacher(db: DB, teacher_id: int, branch_id: int | None) -> User:
    """branch_id None: any branch (a substitute may come from the other branch, owner 28.12.2026)."""
    t = await db.get(User, teacher_id)
    if t is None or t.kind != UserKind.STAFF or not t.is_active or t.archived_at is not None:
        raise bad_request("Учитель не найден")
    if branch_id is not None and not await db.scalar(select(UserBranch.id).where(UserBranch.user_id == t.id, UserBranch.branch_id == branch_id)):
        raise bad_request("Учитель не работает в этом филиале")
    return t


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(db: DB, actor: Actor = require("schedule", "view"), branch_id: int | None = None,
                      level_id: int | None = None, teacher_id: int | None = None, archived: bool = False,
                      kind: str | None = Query(default=None, pattern="^(group|duo|individual|club)$")) -> list[GroupOut]:
    q = select(Group).where(group_filter(actor))
    if kind:
        q = q.where(Group.kind == kind)
    q = q.where(Group.archived_at.is_not(None) if archived else Group.archived_at.is_(None))
    if branch_id:
        q = q.where(Group.branch_id == branch_id)
    if level_id:
        q = q.where(Group.level_id == level_id)
    if teacher_id:
        q = q.where(Group.teacher_id == teacher_id)
    return [await _group_out(db, g) for g in await db.scalars(q.order_by(Group.name))]


@router.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(body: GroupIn, db: DB, actor: Actor = require("schedule", "create")) -> GroupOut:
    actor.ensure_branch("schedule", "create", body.branch_id)
    if body.level_id and await db.get(Level, body.level_id) is None:
        raise bad_request("Уровень не найден")
    await _check_teacher(db, body.teacher_id, body.branch_id)
    g = Group(**body.model_dump())
    g.capacity = min(g.capacity, KIND_CAPACITY.get(g.kind, g.capacity))
    db.add(g)
    await db.flush()
    await chats.ensure_group_chat(db, g)
    await write_audit(db, actor_id=actor.id, action="group.create", entity="group", entity_id=g.id, branch_id=g.branch_id,
                      ip=actor.ip, after=snapshot(g, ["name", "level_id", "teacher_id", "room_id"]))
    await db.commit()
    return await _group_out(db, g)


@router.get("/groups/{group_id}", response_model=GroupOut)
async def get_group(group_id: int, db: DB, actor: Actor = require("schedule", "view")) -> GroupOut:
    return await _group_out(db, await _get_group(db, actor, group_id))


@router.get("/groups/{group_id}/methodics")
async def group_methodics(group_id: int, db: DB, actor: Actor = require("schedule", "view")) -> dict:
    """«Методика» of the group page (owner, 05.12.2026): the held lessons with the plan lesson the teacher picked and
    his description. A lesson is «не по плану» when the picked row is not the one right after the row of the group's
    lesson before it; the description then tells why."""
    g = await _get_group(db, actor, group_id)
    rows = plan.numbered(await plan.items(db, g.level_id))
    by_id = {r["id"]: r for r in rows}
    held = (await db.execute(
        select(Lesson, User.full_name).join(User, User.id == func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id))
        .where(Lesson.group_id == g.id, Lesson.attendance_marked_at.is_not(None), Lesson.status != LessonStatus.CANCELLED,
               Lesson.is_support.is_(False), Lesson.is_trial.is_(False)).order_by(Lesson.starts_at, Lesson.id))).all()
    gone = {x.plan_item_id for x, _ in held if x.plan_item_id} - set(by_id)
    if gone:  # a row removed from the plan later, or of the level the group studied before
        for it in await db.scalars(select(PlanItem).where(PlanItem.id.in_(gone))):
            by_id[it.id] = {"id": it.id, "no": 0, "month": it.month, "num": 0, "title": it.title, "kind": it.kind}
    out, prev_no, done = [], None, set()
    for x, teacher in held:
        r = by_id.get(x.plan_item_id) if x.plan_item_id else None
        no = r["no"] if r and r["no"] and x.level_id == g.level_id else None
        expected = None if prev_no is None else prev_no + 1
        off = bool(rows) and x.level_id == g.level_id and (no is None or (expected is not None and no != expected))
        out.append({"lesson_id": x.id, "at": x.starts_at, "teacher": teacher, "plan_no": no,
                    "plan_title": r["title"] if r else None, "plan_kind": r["kind"] if r else None,
                    "month": r["month"] if r else None, "num": r["num"] if r else None,
                    "note": x.topic, "off_plan": off,
                    "expected": next((p["title"] for p in rows if p["no"] == expected), None) if off and expected else None})
        if no:
            prev_no = no
            done.add(no)
    out.reverse()
    return {"total": len(rows), "done": len(done), "off_plan": sum(1 for o in out if o["off_plan"]), "items": out[:200]}


async def sync_lesson_levels(db, g: Group) -> int:
    """The group's level was changed: its lessons not marked yet go by the new level (level on the schedule, the
    lesson plan, the teacher's rate of the level). Lessons already marked keep the level they were taught at;
    a marked lesson that has no level at all gets the group's."""
    n = 0
    for lesson in await db.scalars(select(Lesson).where(
            Lesson.group_id == g.id, Lesson.status != LessonStatus.CANCELLED, Lesson.is_support.is_(False),
            Lesson.level_id.is_distinct_from(g.level_id),
            or_(Lesson.attendance_marked_at.is_(None), Lesson.level_id.is_(None)))):  # no level at all is never right
        lesson.level_id = g.level_id
        if lesson.plan_item_id is not None:  # a row of the old level's plan
            lesson.plan_item_id = None
        n += 1
    return n


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(group_id: int, body: GroupIn, db: DB, actor: Actor = require("schedule", "edit")) -> GroupOut:
    g = await _get_group(db, actor, group_id)
    actor.ensure_branch("schedule", "edit", g.branch_id)
    if body.branch_id != g.branch_id:
        raise bad_request("Филиал группы не меняется — создайте новую группу и переведите учеников")
    before = snapshot(g, ["name", "level_id", "teacher_id", "room_id", "capacity", "status", "kind"])
    old_teacher = g.teacher_id
    if body.teacher_id != g.teacher_id:
        await _check_teacher(db, body.teacher_id, g.branch_id)
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    g.capacity = min(g.capacity, KIND_CAPACITY.get(g.kind, g.capacity))
    if before["level_id"] != g.level_id:
        await sync_lesson_levels(db, g)
    if old_teacher != g.teacher_id:
        await chats.change_group_teacher(db, g, old_teacher)
        # Future planned lessons follow the new teacher.
        for lesson in await db.scalars(select(Lesson).where(Lesson.group_id == g.id, Lesson.starts_at > now(),
                                                             Lesson.status == LessonStatus.PLANNED, Lesson.teacher_id == old_teacher)):
            lesson.teacher_id = g.teacher_id
        for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id)):
            r.teacher_id = g.teacher_id
    await write_audit(db, actor_id=actor.id, action="group.update", entity="group", entity_id=g.id, branch_id=g.branch_id,
                      ip=actor.ip, before=before, after=snapshot(g, list(before)))
    try:
        await db.commit()
    except IntegrityError:
        raise conflict("У нового учителя пересекаются уроки — проверьте расписание") from None
    return await _group_out(db, g)


class ArchiveIn(In):
    finished_on: date | None = None  # «Группа закончила»: today when empty, up to 31 days back


@router.post("/groups/{group_id}/archive", status_code=204)
async def archive_group(group_id: int, db: DB, body: ArchiveIn | None = None, actor: Actor = require("students", "archive")) -> None:
    """«Завершить группу»: only admins (owner, branch admin). The group goes to the archive, history stays.
    finished_on is the last day the group studied: managers often press the button a few days late."""
    g = await _get_group(db, actor, group_id)
    fin = (body.finished_on if body else None) or today()
    if fin > today():
        raise bad_request("Дата завершения не может быть позже сегодняшнего дня")
    if fin < today() - timedelta(days=31):
        raise bad_request("Дату завершения можно поставить не больше чем на 31 день назад")
    after = at_local(fin + timedelta(days=1), time(0, 0))
    if fin < today():
        held = (await db.scalars(select(Lesson.starts_at).where(
            Lesson.group_id == g.id, Lesson.starts_at >= after, Lesson.status != LessonStatus.CANCELLED,
            or_(Lesson.attendance_marked_at.is_not(None), Lesson.status == LessonStatus.DONE)).order_by(Lesson.starts_at))).all()
        if held:
            days = ", ".join(f"{local(x):%d.%m}" for x in held[:6])
            raise conflict(f"После этой даты у группы есть проведённые уроки: {days}. Выберите дату не раньше последнего урока.")
    g.archived_at = now()
    g.status = "finished"
    cancelled, gone = 0, []
    cut = now() if fin == today() else after
    for lesson in await db.scalars(select(Lesson).where(Lesson.group_id == g.id, Lesson.starts_at >= cut,
                                                         Lesson.status == LessonStatus.PLANNED)):
        lesson.status, lesson.cancel_reason = LessonStatus.CANCELLED, "Группа закрыта"
        cancelled += 1
    # «Завершить»: nobody stays a member of an archived group, and its schedule stops making lessons.
    end = fin if fin == today() else fin + timedelta(days=1)  # left_on is the first day out
    closed = 0
    for m in await db.scalars(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None))):
        m.left_on = max(end, m.joined_on)
        closed += 1
        gone.append(await db.scalar(select(Student.full_name).where(Student.id == m.student_id)))
    for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id)):
        if r.valid_to is None or r.valid_to > fin:
            r.valid_to = max(fin, r.valid_from)
    await write_audit(db, actor_id=actor.id, action="group.archive", entity="group", entity_id=g.id, branch_id=g.branch_id, ip=actor.ip,
                      after={"members_closed": closed, "finished_on": fin.isoformat(), "lessons_cancelled": cancelled, "students": gone})
    await db.commit()


@router.post("/groups/{group_id}/restore")
async def restore_group(group_id: int, db: DB, preview: bool = False, actor: Actor = require("students", "archive")) -> dict:
    """«Вернуть группу» (owner, 02.12.2026): the reverse of «Завершить группу», for the same administrators."""
    from app.services import group_restore

    g = await db.get(Group, group_id)
    if g is None:
        raise not_found("Группа")
    actor.ensure_branch("students", "archive", g.branch_id)
    out = await group_restore.restore(db, group_id, not preview, actor.id)
    if not out["ok"]:
        raise bad_request(out["error"])
    return out


async def _backdated_notice(db, g: Group, s: Student, since: date, until: date, actor: Actor) -> None:
    """A student entered with a past «в группе с»: the group's teacher is told on screen to fill in the attendance
    of the lessons already held from that day."""
    n = await db.scalar(select(func.count()).select_from(Lesson).where(
        Lesson.group_id == g.id, Lesson.status != LessonStatus.CANCELLED, Lesson.starts_at < now(),
        Lesson.starts_at >= at_local(since, time(0, 0)), Lesson.starts_at < at_local(until, time(0, 0))))
    if not n or not g.teacher_id or g.teacher_id == actor.id:
        return
    await crm.alert(db, g.teacher_id, "attendance", f"{s.full_name} добавлен(а) в группу {g.name} с {since:%d.%m}",
                    body=f"{actor.user.full_name} записал(а) ученика прошлой датой. Заполните посещаемость за прошедшие уроки: {n}.",
                    link=f"/groups/{g.id}")


def _no_balance(actor: Actor) -> bool:
    """Owner, 04.12.2026: a teacher does not see how many lessons or how much money a student has left."""
    return actor.can("students", "view") and actor.scope("students", "view") == OWN and not actor.can("payments", "view")


class MemberIn(In):
    student_id: int
    joined_on: date | None = None  # «в группе с»: today when empty


@router.get("/groups/{group_id}/members")
async def members(group_id: int, db: DB, actor: Actor = require("schedule", "view")) -> list[dict]:
    g = await _get_group(db, actor, group_id)
    rows = (await db.execute(
        select(GroupMember, Student).join(Student, Student.id == GroupMember.student_id)
        .where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None)).order_by(Student.full_name)
    )).all()
    veil = _no_balance(actor)
    return [{"student_id": s.id, "full_name": s.full_name, "joined_on": m.joined_on, "lessons_left": None if veil else s.lessons_left,
             "status": s.status} for m, s in rows]


@router.post("/groups/{group_id}/members", status_code=201)
async def add_member(group_id: int, body: MemberIn, db: DB, actor: Actor = require("students", "edit")) -> dict:
    """Enrol a student without a balance recalculation (first group, or same-price move handled via transfer)."""
    g = await _get_group(db, actor, group_id, "edit")
    if g.kind == "club":
        raise bad_request("В открытый урок учеников не записывают: приходит, кто хочет")
    s = await get_student_scoped(db, actor, body.student_id, "students", "edit")
    active = await db.scalar(select(GroupMember).where(GroupMember.student_id == s.id, GroupMember.left_on.is_(None)))
    if active is not None:
        raise conflict("Ученик уже в группе — используйте перевод")
    cnt = await db.scalar(select(func.count()).select_from(GroupMember).where(GroupMember.group_id == g.id,
                                                                                GroupMember.left_on.is_(None)))
    if cnt >= g.capacity:
        raise conflict(f"В группе нет мест ({cnt}/{g.capacity})")
    since = body.joined_on or today()
    if since != today():
        # Entered late: the student really studies in the group from an earlier day (up to a month back).
        # Owner, 28.11.2026: or starts later (paid today, comes in a week): not on the lists and not charged before that day.
        if since > today() + timedelta(days=AHEAD_DAYS) or since < today() - timedelta(days=BACKDATE_DAYS):
            raise bad_request("Дата «в группе с»: не раньше чем месяц назад и не позже чем через два месяца")
        if g.starts_on and since < g.starts_on:
            raise bad_request(f"Группа открыта {g.starts_on:%d.%m.%Y}: раньше записать нельзя")
        if await db.scalar(select(GroupMember.id).where(GroupMember.student_id == s.id, GroupMember.left_on > since).limit(1)):
            raise bad_request("В эти дни ученик был в другой группе — выберите дату позже")
    db.add(GroupMember(group_id=g.id, student_id=s.id, joined_on=since))
    s.level_id = g.level_id
    if s.status in (StudentStatus.LEAD, StudentStatus.TRIAL, StudentStatus.WAITING):
        s.status = StudentStatus.ACTIVE  # got a group: no longer «ждёт группу»
    await chats.sync_student_in_group_chat(db, g, s, True)
    await write_audit(db, actor_id=actor.id, action="group.member_add", entity="group", entity_id=g.id,
                      branch_id=g.branch_id, ip=actor.ip, after={"student_id": s.id})
    if since < today():
        await _backdated_notice(db, g, s, since, today(), actor)
    await db.commit()
    return {"ok": True}


class MemberSinceIn(In):
    joined_on: date


@router.patch("/groups/{group_id}/members/{student_id}")
async def change_member_since(group_id: int, student_id: int, body: MemberSinceIn, db: DB,
                              actor: Actor = require("students", "edit")) -> dict:
    """«Изменить дату»: the student was entered with the wrong «в группе с». Earlier date → the student shows up
    in the attendance lists of the group's past lessons from that day. Nothing is charged here."""
    g = await _get_group(db, actor, group_id, "edit")
    m = await db.scalar(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.student_id == student_id,
                                                  GroupMember.left_on.is_(None)))
    if m is None:
        raise not_found("Ученик в группе")
    since = body.joined_on
    if since == m.joined_on:
        return {"ok": True}
    if since > today() + timedelta(days=AHEAD_DAYS) or since < today() - timedelta(days=BACKDATE_DAYS):
        raise bad_request("Дата «в группе с»: не раньше чем месяц назад и не позже чем через два месяца")
    if g.starts_on and since < g.starts_on:
        raise bad_request(f"Группа открыта {g.starts_on:%d.%m.%Y}: раньше записать нельзя")
    if await db.scalar(select(GroupMember.id).where(GroupMember.student_id == student_id, GroupMember.id != m.id,
                                                    GroupMember.left_on > since).limit(1)):
        raise bad_request("В эти дни ученик был в другой группе — выберите дату позже")
    if since > m.joined_on:
        # Marked lessons before the new date would be left without a member: fix the attendance first.
        marked = await db.scalar(
            select(func.count()).select_from(Attendance).join(Lesson, Lesson.id == Attendance.lesson_id)
            .where(Attendance.student_id == student_id, Lesson.group_id == g.id,
                   Lesson.starts_at >= at_local(m.joined_on, time(0, 0)), Lesson.starts_at < at_local(since, time(0, 0))))
        if marked:
            raise bad_request("До этой даты у ученика уже отмечены уроки в группе — выберите дату раньше")
    before = {"joined_on": m.joined_on.isoformat()}
    if since < m.joined_on:
        await _backdated_notice(db, g, await db.get(Student, student_id), since, m.joined_on, actor)
    m.joined_on = since
    await write_audit(db, actor_id=actor.id, action="group.member_since", entity="group", entity_id=g.id,
                      branch_id=g.branch_id, ip=actor.ip, before={"student_id": student_id, **before},
                      after={"student_id": student_id, "joined_on": since.isoformat()})
    await db.commit()
    return {"ok": True}


class LevelUpIn(In):
    level_id: int = Field(ge=1)
    on: date
    remove: list[int] = Field(default_factory=list, max_length=100)


def _can_level_up(actor: Actor) -> bool:
    return actor.can("methodist", "edit") or actor.can("students", "archive")


@router.get("/groups/{group_id}/levels")
async def group_levels(group_id: int, db: DB, actor: Actor = require_staff()) -> dict:
    """The group's levels one after another, each finished one with the number of students and certificates."""
    from app.services import group_levels as gl

    g = await _get_group(db, actor, group_id)
    nxt = await db.scalar(select(Level.next_level_id).where(Level.id == g.level_id)) if g.level_id else None
    return {"items": await gl.history(db, g), "next_level_id": nxt, "can_change": _can_level_up(actor) and g.kind != "club"}


@router.post("/groups/{group_id}/level-up")
async def level_up(group_id: int, body: LevelUpIn, db: DB, actor: Actor = require_staff()) -> dict:
    """«Изменить уровень» (owner, 17.12.2026): the methodist moves the group to the next level from a date and takes
    out who does not go on. Up to 92 days back, 31 ahead."""
    from app.services import group_levels as gl

    if not _can_level_up(actor):
        raise forbidden("Уровень группы меняет методист или администратор")
    g = await _get_group(db, actor, group_id)
    if g.kind == "club" or not g.level_id:
        raise bad_request("У этой группы нет уровня")
    if await db.get(Level, body.level_id) is None:
        raise bad_request("Уровень не найден")
    if not today() - timedelta(days=92) <= body.on <= today() + timedelta(days=31):
        raise bad_request("Дата: не раньше чем 92 дня назад и не позже чем через 31 день")
    before = g.level_id
    try:
        out = await gl.level_up(db, g, g.level_id, body.level_id, body.on, set(body.remove), actor.id)
    except ValueError as e:
        raise bad_request(str(e)) from None
    await write_audit(db, actor_id=actor.id, action="group.level_up", entity="group", entity_id=g.id, branch_id=g.branch_id,
                      ip=actor.ip, before={"level_id": before}, after={"level_id": g.level_id, "on": body.on.isoformat(),
                                                                         "removed": body.remove})
    await db.commit()
    return out


@router.get("/students/{student_id}/levels")
async def student_levels(student_id: int, db: DB, actor: Actor = require("students", "view")) -> list[dict]:
    """The levels a student finished with his groups (owner, 17.12.2026)."""
    from app.services import group_levels as gl

    s = await get_student_scoped(db, actor, student_id, "students", "view")
    return await gl.student_levels(db, s.id)


@router.delete("/groups/{group_id}/members/{student_id}", status_code=204)
async def remove_member(group_id: int, student_id: int, db: DB, actor: Actor = require("students", "edit")) -> None:
    g = await _get_group(db, actor, group_id, "edit")
    m = await db.scalar(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.student_id == student_id,
                                                  GroupMember.left_on.is_(None)))
    if m is None:
        raise not_found("Ученик в группе")
    m.left_on = today()
    s = await db.get(Student, student_id)
    await chats.sync_student_in_group_chat(db, g, s, False)
    await db.flush()
    from app.services import retention

    await retention.close_private_group(db, g, s, today(), actor.id)  # an individual group left empty closes itself
    await write_audit(db, actor_id=actor.id, action="group.member_remove", entity="group", entity_id=g.id,
                      branch_id=g.branch_id, ip=actor.ip, before={"student_id": student_id})
    await db.commit()


class RuleIn(In):
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_time: time
    end_time: time
    room_id: int
    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.end_time <= self.start_time:
            raise ValueError("Время окончания должно быть позже начала")
        if any(d < 0 or d > 6 for d in self.weekdays):
            raise ValueError("Дни недели 0–6")
        return self


@router.post("/groups/{group_id}/schedule", status_code=201)
async def add_rule(group_id: int, body: RuleIn, db: DB, actor: Actor = require("schedule", "create")) -> dict:
    g = await _get_group(db, actor, group_id)
    actor.ensure_branch("schedule", "create", g.branch_id)
    room = await db.get(Room, body.room_id)
    if room is None or room.branch_id != g.branch_id or room.archived_at:
        raise bad_request("Кабинет не найден в филиале группы")
    if room.status != "active":
        raise bad_request("Кабинет на ремонте")
    if room.capacity < g.capacity and g.kind != "club":
        raise bad_request(f"Вместимость кабинета {room.capacity} меньше размера группы {g.capacity}")
    if body.valid_from < today() - timedelta(days=BACKDATE_DAYS):
        raise bad_request("Расписание задним числом — не раньше чем месяц назад")
    rule = ScheduleRule(group_id=g.id, weekdays=sorted(set(body.weekdays)), start_time=body.start_time, end_time=body.end_time,
                        room_id=room.id, teacher_id=g.teacher_id, valid_from=body.valid_from, valid_to=body.valid_to)
    db.add(rule)
    await db.flush()
    created, problems = await sched.generate(db, rule, g)
    past = 0
    if body.valid_from < today():
        # The group really started earlier than it is entered: its past lessons appear too, so attendance can be marked.
        if g.starts_on is None or g.starts_on > body.valid_from:
            g.starts_on = body.valid_from
        past, p = await sched.backfill(db, rule, g, body.valid_from, today() - timedelta(days=1))
        created, problems = created + past, p + problems
    if created == 0 and problems:
        # Nothing could be scheduled: don't keep a rule that only produces conflicts.
        await db.delete(rule)
        await db.commit()
        raise conflict(f"Все занятия пересекаются с расписанием: {problems[0]}" + (f" и ещё {len(problems) - 1}" if len(problems) > 1 else ""))
    await write_audit(db, actor_id=actor.id, action="schedule.rule_add", entity="group", entity_id=g.id, branch_id=g.branch_id,
                      ip=actor.ip, after={"weekdays": rule.weekdays, "time": f"{body.start_time}-{body.end_time}", "lessons": created,
                                           "past": past, "from": str(body.valid_from)})
    await db.commit()
    return {"rule_id": rule.id, "created": created, "past": past, "conflicts": problems}


class BackfillIn(In):
    date_from: date
    date_to: date
    branch_id: int | None = None
    members_from_start: bool = True


@router.post("/schedule/backfill")
async def backfill_lessons(body: BackfillIn, db: DB, actor: Actor = require("students", "archive")) -> dict:
    """Admin only: create the past lessons of active schedules for a date range (schedules entered later than the
    lessons really started), so attendance can be marked for them. Nothing existing is changed or deleted."""
    if body.date_from > body.date_to:
        raise bad_request("Дата «с» позже даты «по»")
    if body.date_to >= today():
        raise bad_request("Можно создать только прошедшие уроки — до вчерашнего дня")
    if body.date_from < today() - timedelta(days=62):
        raise bad_request("Не раньше чем за 2 месяца")
    q = (select(ScheduleRule, Group).join(Group, Group.id == ScheduleRule.group_id)
         .where(ScheduleRule.archived_at.is_(None), Group.archived_at.is_(None))
         .order_by(Group.name, ScheduleRule.id))
    if body.branch_id:
        actor.ensure_branch("students", "archive", body.branch_id)
        q = q.where(Group.branch_id == body.branch_id)
    elif actor.scope("students", "archive") != NETWORK:
        q = q.where(Group.branch_id.in_(actor.branch_ids))
    created, members, problems, groups = 0, 0, [], set()
    for rule, g in (await db.execute(q)).all():
        n, p = await sched.backfill(db, rule, g, body.date_from, body.date_to)
        created += n
        problems += p
        if n:
            groups.add(g.id)
            if body.members_from_start:
                members += await sched.members_from(db, g, body.date_from)
    await write_audit(db, actor_id=actor.id, action="schedule.backfill", entity="schedule", entity_id=None,
                      branch_id=body.branch_id, ip=actor.ip,
                      after={"from": str(body.date_from), "to": str(body.date_to), "lessons": created,
                             "groups": len(groups), "members_moved": members})
    await db.commit()
    return {"created": created, "groups": len(groups), "members": members, "conflicts": problems}


class RuleChangeIn(In):
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_time: time
    end_time: time
    room_id: int
    valid_from: date  # the first day of the new schedule

    @model_validator(mode="after")
    def _check(self):
        if self.end_time <= self.start_time:
            raise ValueError("Время окончания должно быть позже начала")
        if any(d < 0 or d > 6 for d in self.weekdays):
            raise ValueError("Дни недели 0–6")
        return self


@router.post("/schedule-rules/{rule_id}/change")
async def change_rule(rule_id: int, body: RuleChangeIn, db: DB, actor: Actor = require("students", "archive")) -> dict:
    """«Изменить расписание» (admin and branch admin only): from `valid_from` the group studies by the new schedule.
    The old one is kept as «старое» with its end date; held lessons and their attendance are not touched; the old
    schedule's lessons from that day on are replaced by the new ones. All or nothing: if any new lesson meets a busy
    room or teacher, nothing is changed and the conflicts are listed, so a group is never left without a schedule."""
    old = await db.get(ScheduleRule, rule_id)
    if old is None:
        raise not_found("Расписание")
    g = await _get_group(db, actor, old.group_id)
    actor.ensure_branch("students", "archive", g.branch_id)
    if old.archived_at is not None or (old.valid_to is not None and old.valid_to < today()):
        raise bad_request("Это расписание уже завершено")
    if not (today() - timedelta(days=BACKDATE_DAYS) <= body.valid_from <= today() + timedelta(days=60)):
        raise bad_request("Новое расписание: не раньше чем месяц назад и не дальше чем через 2 месяца")
    if old.valid_to is not None and body.valid_from > old.valid_to:
        raise bad_request("Дата позже окончания текущего расписания")
    room = await db.get(Room, body.room_id)
    if room is None or room.branch_id != g.branch_id or room.archived_at:
        raise bad_request("Кабинет не найден в филиале группы")
    if room.status != "active":
        raise bad_request("Кабинет на ремонте")
    if room.capacity < g.capacity and g.kind != "club":
        raise bad_request(f"Вместимость кабинета {room.capacity} меньше размера группы {g.capacity}")
    start = at_local(body.valid_from, time(0))
    replaced = 0
    for lesson in await db.scalars(select(Lesson).where(
            Lesson.rule_id == old.id, Lesson.starts_at >= start,
            Lesson.status == LessonStatus.PLANNED, Lesson.attendance_marked_at.is_(None))):  # past unmarked ones too
        lesson.status, lesson.cancel_reason = LessonStatus.CANCELLED, "Расписание изменено"
        replaced += 1
    old.valid_to = body.valid_from - timedelta(days=1)
    if old.valid_to < old.valid_from:
        old.archived_at = now()  # replaced before it ever started
    await db.flush()
    rule = ScheduleRule(group_id=g.id, weekdays=sorted(set(body.weekdays)), start_time=body.start_time, end_time=body.end_time,
                        room_id=room.id, teacher_id=g.teacher_id, valid_from=body.valid_from, valid_to=None)
    db.add(rule)
    await db.flush()
    created, problems = await sched.generate(db, rule, g)
    past = 0
    if body.valid_from < today():
        # Changed late: the group has really studied by the new schedule since that day. Its past lessons appear,
        # marked lessons of the old schedule stay as they are (a new lesson is not put over them).
        past, p = await sched.backfill(db, rule, g, body.valid_from, today() - timedelta(days=1))
        # A day that already has a held lesson of the group is not given a second one.
        held = {local(x).date() for x in await db.scalars(select(Lesson.starts_at).where(
            Lesson.group_id == g.id, Lesson.rule_id != rule.id, Lesson.starts_at >= start, Lesson.starts_at < now(),
            Lesson.status != LessonStatus.CANCELLED, Lesson.attendance_marked_at.is_not(None)))}
        for x in list(await db.scalars(select(Lesson).where(Lesson.rule_id == rule.id, Lesson.starts_at < now()))):
            if local(x.starts_at).date() in held:
                await db.delete(x)
                past -= 1
        created, problems = created + past, p + problems
    if problems:
        await db.rollback()
        raise conflict("Расписание не изменено, есть пересечения: " + "; ".join(problems[:3])
                       + (f" и ещё {len(problems) - 3}" if len(problems) > 3 else ""))
    await write_audit(db, actor_id=actor.id, action="schedule.rule_change", entity="group", entity_id=g.id, branch_id=g.branch_id,
                      ip=actor.ip, before={"rule_id": old.id, "weekdays": old.weekdays, "time": f"{old.start_time}-{old.end_time}"},
                      after={"rule_id": rule.id, "weekdays": rule.weekdays, "time": f"{body.start_time}-{body.end_time}",
                             "from": str(body.valid_from), "lessons": created, "past": past, "replaced": replaced})
    await db.commit()
    return {"rule_id": rule.id, "created": created, "past": past, "replaced": replaced}


@router.delete("/schedule-rules/{rule_id}", status_code=204)
async def end_rule(rule_id: int, db: DB, actor: Actor = require("schedule", "edit")) -> None:
    rule = await db.get(ScheduleRule, rule_id)
    if rule is None:
        raise not_found("Расписание")
    g = await _get_group(db, actor, rule.group_id)
    rule.archived_at, rule.valid_to = now(), today()
    for lesson in await db.scalars(select(Lesson).where(Lesson.rule_id == rule.id, Lesson.starts_at > now(),
                                                         Lesson.status == LessonStatus.PLANNED)):
        lesson.status, lesson.cancel_reason = LessonStatus.CANCELLED, "Расписание изменено"
    await write_audit(db, actor_id=actor.id, action="schedule.rule_end", entity="group", entity_id=g.id, branch_id=g.branch_id, ip=actor.ip)
    await db.commit()


# ---------- lessons ----------
class LessonOut(ORM):
    id: int
    branch_id: int
    group_id: int | None
    student_id: int | None
    level_id: int | None
    teacher_id: int
    actual_teacher_id: int | None
    room_id: int
    starts_at: datetime
    ends_at: datetime
    status: str
    cancel_reason: str | None
    attendance_marked_at: datetime | None
    topic: str | None
    closure_id: int | None = None  # cancelled by «Школа не работает»: not on the grid
    # Speaking Club: the methodist's topic, and the speaker's «by the plan or not» after the lesson
    plan_topic: str | None = None
    on_plan: bool | None = None
    off_plan_note: str | None = None
    group_name: str | None = None
    # group | duo | individual: lessons of an individual student (no group) are «individual»
    kind: str = "group"
    teacher_name: str | None = None
    room_name: str | None = None
    trials: int = 0
    # support lesson: who it is for
    students: list[str] = []
    # moved lesson: where it came from; a lesson cancelled by a move: where it went
    moved_from_id: int | None = None
    moved_from_at: datetime | None = None
    moved_to_id: int | None = None
    moved_to_at: datetime | None = None
    # individual / duo lesson whose every student is frozen that day: shown «Заморожено», attendance closed
    frozen: bool = False
    # level plan: what is taught; plan_guess = not picked by the teacher yet, the next row by the group's progress
    plan_item_id: int | None = None
    plan_no: int | None = None
    plan_title: str | None = None
    plan_kind: str | None = None
    plan_guess: bool = False
    # a test of the bank planned for this lesson
    test_session_id: int | None = None
    test_title: str | None = None
    trial_block: str | None = None  # «Final Test» / «Progress Test»: no trial visitors at this lesson (owner, 15.12.2026)
    test_status: str | None = None


async def _frozen_lessons(db: DB, lessons: list[Lesson]) -> set[int]:
    """Individual and duo lessons where every student is on a freeze that day."""
    from app.models import Freeze

    gids = {x.group_id for x in lessons if x.group_id}
    small = set((await db.scalars(select(Group.id).where(Group.id.in_(gids), Group.kind.in_(("individual", "duo"))))).all()) if gids else set()
    cand = [x for x in lessons if not x.is_support and not x.is_trial and x.status != LessonStatus.CANCELLED
            and ((x.group_id in small) if x.group_id else x.student_id is not None)]
    if not cand:
        return set()
    mem = (await db.execute(select(GroupMember.group_id, GroupMember.student_id, GroupMember.joined_on, GroupMember.left_on)
                            .where(GroupMember.group_id.in_(small)))).all() if small else []
    sids = {m[1] for m in mem} | {x.student_id for x in cand if x.student_id}
    fr: dict[int, list] = {}
    if sids:
        for sid, a, b in (await db.execute(select(Freeze.student_id, Freeze.starts_on,
                                                  func.coalesce(Freeze.ended_early_on, Freeze.ends_on))
                                           .where(Freeze.student_id.in_(sids)))).all():
            fr.setdefault(sid, []).append((a, b))
    out = set()
    for x in cand:
        d = local(x.starts_at).date()
        who = ([sid for gid, sid, j, l in mem if gid == x.group_id and j <= d and (l is None or l > d)]
               if x.group_id else [x.student_id])
        if who and all(any(a <= d < b for a, b in fr.get(sid, ())) for sid in who):
            out.add(x.id)
    return out


def lesson_filter(actor: Actor):
    """Lessons visible through the schedule, or — for attendance-only roles — through attendance."""
    module = "schedule" if actor.can("schedule", "view") else "attendance"
    scope = actor.scope(module, "view")
    if scope == NETWORK:
        return true()
    if scope == OWN:
        return or_(Lesson.teacher_id == actor.id, Lesson.actual_teacher_id == actor.id)
    return Lesson.branch_id.in_(actor.branch_ids or {-1})


def sees_plan(actor) -> bool:
    """Owner, 02.12.2026: what a group's coming lesson will be by the plan is shown to the admins and the methodist
    only. A teacher picks the lesson of the plan himself when he marks the attendance."""
    return actor.can("students", "archive") or any(
        "методист" in (actor.all_roles.get(c) or "").lower() for c in actor.role_codes)


async def _lesson_outs(db: DB, lessons: list[Lesson], guess: bool = True) -> list[LessonOut]:
    gids = {x.group_id for x in lessons if x.group_id}
    uids = {x.teacher_id for x in lessons} | {x.actual_teacher_id for x in lessons if x.actual_teacher_id}
    rids = {x.room_id for x in lessons}
    grows = (await db.execute(select(Group.id, Group.name, Group.kind).where(Group.id.in_(gids)))).all() if gids else []
    gn = {i: n for i, n, _ in grows}
    gk = {i: k for i, _, k in grows}
    un = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids)))).all()) if uids else {}
    rn = dict((await db.execute(select(Room.id, Room.name).where(Room.id.in_(rids)))).all()) if rids else {}
    lids = [x.id for x in lessons]
    trials = dict((await db.execute(select(Lead.trial_lesson_id, func.count()).where(Lead.trial_lesson_id.in_(lids))
                                    .group_by(Lead.trial_lesson_id))).all()) if lids else {}
    sup: dict[int, list[str]] = {}
    sup_ids = [x.id for x in lessons if x.is_support]
    if sup_ids:
        for lid, name in (await db.execute(select(LessonStudent.lesson_id, Student.full_name)
                                           .join(Student, Student.id == LessonStudent.student_id)
                                           .where(LessonStudent.lesson_id.in_(sup_ids)).order_by(Student.full_name))).all():
            sup.setdefault(lid, []).append(name)
    src = [x.moved_from_id for x in lessons if x.moved_from_id]
    came = dict((await db.execute(select(Lesson.id, Lesson.starts_at).where(Lesson.id.in_(src)))).all()) if src else {}
    gone_ids = [x.id for x in lessons if x.status == LessonStatus.CANCELLED]
    went = {old: (nid, at) for old, nid, at in (await db.execute(
        select(Lesson.moved_from_id, Lesson.id, Lesson.starts_at).where(Lesson.moved_from_id.in_(gone_ids)))).all()} if gone_ids else {}
    frozen = await _frozen_lessons(db, lessons)
    planned = await plan.forecast(db, lessons)
    test_days = await plan.test_day(db, lessons)
    from app.models import Test, TestSession
    tests = {lid: (sid, title, st) for lid, sid, title, st in (await db.execute(
        select(TestSession.lesson_id, TestSession.id, Test.title, TestSession.status).join(Test, Test.id == TestSession.test_id)
        .where(TestSession.lesson_id.in_(lids), TestSession.archived_at.is_(None)).order_by(TestSession.id))).all()} if lids else {}
    out = []
    for x in lessons:
        o = LessonOut.model_validate(x)
        if x.id in tests:
            o.test_session_id, o.test_title, o.test_status = tests[x.id]
        if x.id in planned:
            row, is_guess = planned[x.id]
            if guess or not is_guess:
                o.plan_guess = is_guess
                o.plan_item_id, o.plan_no, o.plan_title, o.plan_kind = row["id"], row["no"] or None, row["title"], row["kind"]
        o.frozen = x.id in frozen
        o.trial_block = test_days.get(x.id)
        o.moved_from_at = came.get(x.moved_from_id) if x.moved_from_id else None
        if x.id in went:
            o.moved_to_id, o.moved_to_at = went[x.id]
        o.students = sup.get(x.id, [])
        o.group_name = (gn.get(x.group_id) if x.group_id else "Пробный урок" if x.is_trial
                        else "Support-урок" + (f" · {x.topic}" if x.topic else "") if x.is_support else "Индивидуально")
        o.kind = "support" if x.is_support else gk.get(x.group_id, "group") if x.group_id else "individual"
        o.teacher_name = un.get(x.actual_teacher_id or x.teacher_id)
        o.room_name = rn.get(x.room_id)
        o.trials = trials.get(x.id, 0)
        out.append(o)
    return out


@router.get("/lessons", response_model=list[LessonOut])
async def list_lessons(
    db: DB, actor: Actor = require_staff(), date_from: date = Query(alias="from"), date_to: date = Query(alias="to"),
    branch_id: int | None = None, room_id: int | None = None, teacher_id: int | None = None, group_id: int | None = None,
    include_cancelled: bool = False, kind: str | None = Query(default=None, pattern="^(group|duo|individual|support|club)$"),
) -> list[LessonOut]:
    if not (actor.can("schedule", "view") or actor.can("attendance", "view")):
        raise forbidden()
    if (date_to - date_from).days > 62:
        raise bad_request("Период не больше 2 месяцев")
    from app.services.clock import local_range

    start, end = local_range(date_from, date_to)
    q = select(Lesson).where(lesson_filter(actor), Lesson.starts_at >= start, Lesson.starts_at < end)
    if not include_cancelled:
        q = q.where(Lesson.status != LessonStatus.CANCELLED)
    if branch_id:
        q = q.where(Lesson.branch_id == branch_id)
    if room_id:
        q = q.where(Lesson.room_id == room_id)
    if teacher_id:
        q = q.where(or_(Lesson.teacher_id == teacher_id, Lesson.actual_teacher_id == teacher_id))
    if group_id:
        q = q.where(Lesson.group_id == group_id)
    if kind == "support":
        q = q.where(Lesson.is_support.is_(True))
    elif kind == "individual":
        q = q.where(Lesson.is_support.is_(False), or_(Lesson.group_id.is_(None), Lesson.group_id.in_(select(Group.id).where(Group.kind == "individual"))))
    elif kind:
        q = q.where(Lesson.group_id.in_(select(Group.id).where(Group.kind == kind)))
    return await _lesson_outs(db, list(await db.scalars(q.order_by(Lesson.starts_at).limit(3000))), guess=sees_plan(actor))


# Owner, 10.12.2026: a support lesson is no longer made in the timetable. The teacher asks for it with a task, the
# branch admin sets the time and the teacher there (modules/work/support.py).
SUPPORT_BY_TASK_ONLY = True


class LessonIn(In):
    group_id: int | None = None
    student_id: int | None = None
    teacher_id: int
    room_id: int
    starts_at: datetime
    ends_at: datetime
    topic: str | None = Field(default=None, max_length=255)
    # Support lesson: a make-up lesson of a teacher with a few picked students (or none), no group
    support: bool = False
    student_ids: list[int] = Field(default_factory=list, max_length=20)


@router.post("/lessons", response_model=LessonOut, status_code=201)
async def create_lesson(body: LessonIn, db: DB, actor: Actor = require("schedule", "create")) -> LessonOut:
    if body.ends_at <= body.starts_at:
        raise bad_request("Время окончания должно быть позже начала")
    room = await db.get(Room, body.room_id)
    if room is None:
        raise bad_request("Кабинет не найден")
    actor.ensure_branch("schedule", "create", room.branch_id)
    await _check_teacher(db, body.teacher_id, room.branch_id)
    level_id = None
    if body.group_id:
        g = await _get_group(db, actor, body.group_id)
        level_id = g.level_id
    elif body.student_id:
        s = await get_student_scoped(db, actor, body.student_id)
        level_id = s.level_id
    elif body.support:
        if SUPPORT_BY_TASK_ONLY:
            raise bad_request("Support-урок создаётся только через задачу: Задачи → «Support-урок»")
        support_students = [await get_student_scoped(db, actor, sid) for sid in dict.fromkeys(body.student_ids)]
    else:
        raise bad_request("Укажите группу или ученика")
    from app.services.closures import refuse_if_closed

    await refuse_if_closed(db, body.starts_at, room.branch_id)
    if c := await sched.conflicts(db, room_id=room.id, teacher_id=body.teacher_id, starts_at=body.starts_at, ends_at=body.ends_at):
        raise conflict(c[0])
    lesson = Lesson(branch_id=room.branch_id, group_id=body.group_id, student_id=body.student_id, level_id=level_id,
                    teacher_id=body.teacher_id, room_id=room.id, starts_at=body.starts_at, ends_at=body.ends_at, topic=body.topic,
                    is_support=body.support and not body.group_id and not body.student_id)
    db.add(lesson)
    try:
        await db.flush()
    except IntegrityError:
        raise conflict("Кабинет или учитель заняты в это время") from None
    if lesson.is_support:
        for s in support_students:
            db.add(LessonStudent(lesson_id=lesson.id, student_id=s.id))
    await write_audit(db, actor_id=actor.id, action="lesson.create", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=actor.ip)
    await db.commit()
    return (await _lesson_outs(db, [lesson]))[0]


async def _get_lesson(db: DB, actor: Actor, lesson_id: int) -> Lesson:
    lesson = await db.scalar(select(Lesson).where(Lesson.id == lesson_id, lesson_filter(actor)))
    if lesson is None:
        raise not_found("Урок")
    return lesson


async def _notify_group(db: DB, lesson: Lesson, code: str, variables: dict) -> None:
    if not lesson.group_id:
        if lesson.student_id:
            s = await db.get(Student, lesson.student_id)
            await notify_guardians(db, s, code, variables, ref=("lesson", lesson.id))
        return
    students = await db.scalars(select(Student).join(GroupMember, GroupMember.student_id == Student.id)
                                .where(GroupMember.group_id == lesson.group_id, GroupMember.left_on.is_(None)))
    for s in students:
        await notify_guardians(db, s, code, variables, ref=("lesson", lesson.id))


class CancelIn(In):
    reason: str = Field(min_length=3, max_length=255)


async def do_cancel(db, lesson: Lesson, reason: str, actor_id: int, ip: str | None) -> None:
    """Cancels a planned lesson: the group is told, the audit keeps who and why."""
    if lesson.status != LessonStatus.PLANNED:
        raise bad_request("Отменить можно только запланированный урок")
    lesson.status, lesson.cancel_reason = LessonStatus.CANCELLED, reason
    g = await db.get(Group, lesson.group_id) if lesson.group_id else None
    loc = local(lesson.starts_at)
    await _notify_group(db, lesson, "lesson_cancel", {"group": g.name if g else "", "date": f"{loc:%d.%m}",
                                                      "time": f"{loc:%H:%M}", "reason": reason})
    await write_audit(db, actor_id=actor_id, action="lesson.cancel", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=ip, after={"reason": reason})


@router.post("/lessons/{lesson_id}/cancel", response_model=LessonOut)
async def cancel_lesson(lesson_id: int, body: CancelIn, db: DB, actor: Actor = require("schedule", "edit")) -> LessonOut:
    """Owner, 22.12.2026: only the admin (and the methodist) cancel at once; a teacher sends a request with the reason
    and the branch admin approves it (POST /lessons/{id}/change-request)."""
    lesson = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("schedule", "edit", lesson.branch_id)
    if not await _may_reschedule(db, actor):
        raise forbidden("Отмену утверждает администратор филиала: отправьте запрос с причиной")
    await do_cancel(db, lesson, body.reason, actor.id, actor.ip)
    from app.modules.work.lesson_change import tell_methodists

    await tell_methodists(db, lesson, f"Урок отменён: {body.reason}", actor.id)
    await db.commit()
    return (await _lesson_outs(db, [lesson]))[0]


@router.delete("/lessons/{lesson_id}", status_code=204)
async def delete_lesson(lesson_id: int, db: DB, actor: Actor = require("students", "archive")) -> None:
    """«Удалить урок» (admins only): a lesson created by mistake. A lesson that already has attendance, ratings,
    homework, a trial visitor or pay can only be cancelled, so that history and money stay correct."""
    lesson = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("students", "archive", lesson.branch_id)
    used = any([
        await db.scalar(select(Attendance.id).where(Attendance.lesson_id == lesson.id).limit(1)),
        await db.scalar(select(LessonRating.id).where(LessonRating.lesson_id == lesson.id).limit(1)),
        await db.scalar(select(Homework.id).where(Homework.lesson_id == lesson.id).limit(1)),
        await db.scalar(select(Lead.id).where(Lead.trial_lesson_id == lesson.id).limit(1)),
        await db.scalar(select(Lesson.id).where(Lesson.moved_from_id == lesson.id).limit(1)),
        await db.scalar(select(Accrual.id).where(Accrual.ref_type == "lesson", Accrual.ref_id == lesson.id).limit(1)),
    ])
    if used:
        raise conflict("У урока уже есть отметки, оценки или начисления: его можно только отменить")
    await write_audit(db, actor_id=actor.id, action="lesson.delete", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=actor.ip, before=snapshot(lesson))
    await db.delete(lesson)
    await db.commit()


async def _may_reschedule(db, actor: Actor) -> bool:
    """Owner's rule (21.11.2026): moving a lesson and setting a substitute is for the admin (owner, branch admin)
    and the methodist only."""
    return actor.can("students", "archive") or await retention.is_methodist(db, actor.id)


@router.get("/lesson-rights")
async def lesson_rights(db: DB, actor: Actor = require_staff()) -> dict:
    return {"reschedule": actor.can("schedule", "view") and await _may_reschedule(db, actor)}


class MoveIn(In):
    starts_at: datetime
    ends_at: datetime
    room_id: int | None = None
    reason: str | None = Field(default=None, max_length=255)


def _check_move_time(old: Lesson, starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise bad_request("Время окончания должно быть позже начала")
    if local(starts_at).date() < today() - timedelta(days=BACKDATE_DAYS):
        raise bad_request(f"Перенести можно не дальше чем на {BACKDATE_DAYS} дней назад")
    if old.status == LessonStatus.DONE or old.attendance_marked_at is not None:
        # A held lesson keeps its marks and the teacher's pay, so it stays in its month and in the past.
        a, b = local(old.starts_at), local(starts_at)
        if (a.year, a.month) != (b.year, b.month):
            raise bad_request("Проведённый урок переносят только внутри того же месяца")
        if b.date() > today():
            raise bad_request("Проведённый урок нельзя перенести на будущую дату")


@router.get("/lessons/{lesson_id}/move-options")
async def move_options(lesson_id: int, db: DB, starts_at: datetime, ends_at: datetime,
                       actor: Actor = require("schedule", "view")) -> dict:
    """«Перенести»: the time is picked first, then one of the rooms that are free at that time."""
    old = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("schedule", "view", old.branch_id)
    if ends_at <= starts_at:
        raise bad_request("Время окончания должно быть позже начала")
    teacher = old.actual_teacher_id or old.teacher_id
    busy = (await db.execute(select(Lesson.room_id, func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id)).where(
        Lesson.status != LessonStatus.CANCELLED, Lesson.id != old.id, Lesson.starts_at < ends_at, Lesson.ends_at > starts_at,
        Lesson.branch_id == old.branch_id))).all()
    teacher_busy = bool(await db.scalar(select(Lesson.id).where(
        Lesson.status != LessonStatus.CANCELLED, Lesson.id != old.id, Lesson.starts_at < ends_at, Lesson.ends_at > starts_at,
        func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id) == teacher).limit(1)))
    return {"busy_room_ids": sorted({r for r, _ in busy if r}), "teacher_busy": teacher_busy}


async def do_move(db, old: Lesson, starts_at: datetime, ends_at: datetime, room_id: int | None, reason: str,
                  actor_id: int, ip: str | None) -> Lesson:
    """One lesson to another time and, if needed, another room. A lesson that is not held yet is replaced by a new
    one (the old one stays as cancelled «Перенос»); a held lesson just changes its time and room, marks and pay stay."""
    if old.status == LessonStatus.CANCELLED:
        raise bad_request("Урок отменён")
    _check_move_time(old, starts_at, ends_at)
    from app.services.closures import refuse_if_closed

    await refuse_if_closed(db, starts_at, old.branch_id)
    if room_id and room_id != old.room_id:
        room = await db.get(Room, room_id)
        if room is None or room.branch_id != old.branch_id:
            raise not_found("Кабинет")
    room_id = room_id or old.room_id
    teacher = old.actual_teacher_id or old.teacher_id
    if c := await sched.conflicts(db, room_id=room_id, teacher_id=teacher, starts_at=starts_at, ends_at=ends_at,
                                  exclude_id=old.id):
        raise conflict(c[0])
    before = {"starts_at": old.starts_at.isoformat(), "room_id": old.room_id}
    if old.status == LessonStatus.DONE or old.attendance_marked_at is not None:
        old.starts_at, old.ends_at, old.room_id = starts_at, ends_at, room_id
        try:
            await db.flush()
        except IntegrityError:
            raise conflict("Кабинет или учитель заняты в это время") from None
        await write_audit(db, actor_id=actor_id, action="lesson.move", entity="lesson", entity_id=old.id, branch_id=old.branch_id,
                          ip=ip, before=before, after={"starts_at": old.starts_at.isoformat(), "room_id": room_id, "held": True},
                          note=reason or None)
        return old
    old.status, old.cancel_reason = LessonStatus.CANCELLED, f"Перенос: {reason}" if reason else "Перенос"
    await db.flush()
    new = Lesson(branch_id=old.branch_id, group_id=old.group_id, student_id=old.student_id, level_id=old.level_id,
                 teacher_id=old.teacher_id, actual_teacher_id=old.actual_teacher_id, room_id=room_id,
                 starts_at=starts_at, ends_at=ends_at, moved_from_id=old.id, topic=old.topic)
    new.is_support, new.is_trial = old.is_support, old.is_trial
    db.add(new)
    try:
        await db.flush()
    except IntegrityError:
        raise conflict("Кабинет или учитель заняты в это время") from None
    for ls in await db.scalars(select(LessonStudent).where(LessonStudent.lesson_id == old.id)):
        ls.lesson_id = new.id
    for lead in await db.scalars(select(Lead).where(Lead.trial_lesson_id == old.id)):
        lead.trial_lesson_id = new.id
    if new.starts_at > now():
        g = await db.get(Group, old.group_id) if old.group_id else None
        loc = local(new.starts_at)
        await _notify_group(db, new, "lesson_move", {"group": g.name if g else "", "date": f"{loc:%d.%m}", "time": f"{loc:%H:%M}",
                                                     "reason": reason or "изменение расписания"})
    await write_audit(db, actor_id=actor_id, action="lesson.move", entity="lesson", entity_id=old.id, branch_id=old.branch_id,
                      ip=ip, before=before, after={"lesson_id": new.id, "starts_at": new.starts_at.isoformat(), "room_id": room_id})
    return new


@router.post("/lessons/{lesson_id}/move", response_model=LessonOut)
async def move_lesson(lesson_id: int, body: MoveIn, db: DB, actor: Actor = require("schedule", "view")) -> LessonOut:
    """The admin and the methodist move at once; a teacher asks the branch admin (POST /lessons/{id}/change-request)."""
    old = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("schedule", "view", old.branch_id)
    if not await _may_reschedule(db, actor):
        raise forbidden("Перенос утверждает администратор филиала: отправьте запрос с причиной")
    reason = (body.reason or "").strip()
    new = await do_move(db, old, body.starts_at, body.ends_at, body.room_id, reason, actor.id, actor.ip)
    from app.modules.work.lesson_change import tell_methodists

    loc = local(new.starts_at)
    await tell_methodists(db, new, f"Урок перенесён на {loc:%d.%m %H:%M}" + (f": {reason}" if reason else ""), actor.id)
    await db.commit()
    return (await _lesson_outs(db, [new]))[0]


class SubstituteIn(In):
    teacher_id: int


@router.post("/lessons/{lesson_id}/substitute", response_model=LessonOut)
async def substitute(lesson_id: int, body: SubstituteIn, db: DB, actor: Actor = require("schedule", "view")) -> LessonOut:
    """ТЗ 4.2: the lesson is paid to the teacher who actually taught it."""
    lesson = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("schedule", "view", lesson.branch_id)
    if not await _may_reschedule(db, actor):
        raise forbidden("Ставить замену может только администратор или методист")
    await _check_teacher(db, body.teacher_id, None)
    if lesson.status == LessonStatus.CANCELLED:
        raise bad_request("Урок отменён")
    # A substitute may be busy with their own lesson at this time: for this one lesson they run both.
    before = lesson.actual_teacher_id
    lesson.actual_teacher_id = None if body.teacher_id == lesson.teacher_id else body.teacher_id
    if lesson.attendance_marked_at is not None:
        # Already held and paid: the pay moves to the teacher who actually taught it.
        group = await db.get(Group, lesson.group_id) if lesson.group_id else None
        trial_counts = await trial_counts_in_n(db, lesson)
        n = sum(1 for x in await db.scalars(select(Attendance).where(Attendance.lesson_id == lesson.id))
                if x.status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE) and (x.student_id or trial_counts))
        await accrue_lesson(db, teacher_id=lesson.actual_teacher_id or lesson.teacher_id, lesson_id=lesson.id, n=n,
                            on=local(lesson.starts_at).date(), branch_id=lesson.branch_id,
                            group_name=group.name if group else ("Support" + (f" «{lesson.topic}»" if lesson.topic else "")) if lesson.is_support else "индивидуально",
                            actor_id=actor.id, kind="support" if lesson.is_support else group.kind if group else "individual")
    await write_audit(db, actor_id=actor.id, action="lesson.substitute", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=actor.ip, before={"actual_teacher_id": before},
                      after={"actual_teacher_id": lesson.actual_teacher_id})
    await db.commit()
    return (await _lesson_outs(db, [lesson]))[0]


async def _test_ahead(db: DB, lesson: Lesson, group: Group | None, row) -> None:
    """The next lesson by the plan is a progress or final test: the methodists are told to prepare it."""
    if group is None or row.kind in plan.TESTS:
        return
    nxt = await plan.next_row(db, row)
    if nxt is None or nxt.kind not in plan.TESTS:
        return
    teacher = await db.get(User, lesson.actual_teacher_id or lesson.teacher_id)
    for uid in await retention.methodists(db, lesson.branch_id):
        await crm.alert(db, uid, "attendance", f"{group.name}: следующий урок {nxt.title}",
                        body=f"Создайте тест и дайте доступ учителю: {teacher.full_name if teacher else ''}.",
                        link=f"/groups/{group.id}")


# ---------- attendance (ТЗ 7.1) ----------
class RosterRow(In):
    student_id: int | None
    lead_id: int | None
    full_name: str = Field(max_length=255)
    is_trial: bool
    status: str | None = Field(max_length=255)
    grade: int | None
    comment: str | None = Field(max_length=4000)
    stars: int
    lessons_left: int | None
    frozen: bool = False
    blocked: bool = False
    # owner 23.12.2026: a trial visitor who came needs the teacher's level and description, saved with the marks
    trial_level_id: int | None = None
    trial_note: str | None = Field(default=None, max_length=4000)


class Roster(BaseModel):
    lesson: LessonOut
    can_edit: bool
    needs_reason: bool
    rows: list[RosterRow]
    # the level's plan: the teacher must pick what was taught (empty = the level has no plan, nothing to pick)
    plan: list[dict] = []
    # only an ordinary group goes by the plan lesson by lesson: there the pick is a must (owner, 27.11.2026)
    plan_required: bool = False
    # the teacher's pay of the lesson with its corrections: only for who may correct it (administrators)
    pay: dict | None = None
    # Speaking Club: this person may set the planned topic (methodist, administrators)
    can_plan_topic: bool = False


async def _edit_rights(db: DB, actor: Actor, lesson: Lesson) -> tuple[bool, bool]:
    """(can_edit, needs_reason). The teacher marks from the lesson start until the end of the window — setting
    «attendance_teacher_window»: "same_day" (default) or a number of hours after the lesson ends; later only
    staff with attendance.edit_past, always with a reason (ТЗ 7.1, 10.5)."""
    t = now()
    is_teacher = actor.id in (lesson.teacher_id, lesson.actual_teacher_id)
    window = await setting(db, "attendance_teacher_window")
    closes = (lesson.ends_at + timedelta(hours=int(window)) if str(window).isdigit()
              else end_of_local_day(lesson.starts_at))
    in_window = lesson.starts_at - timedelta(minutes=15) <= t < closes
    if actor.can("attendance", "mark") and in_window:
        scope = actor.scope("attendance", "mark")
        if scope != OWN or is_teacher:
            return True, False
    # owner, 30.11.2026: a closed lesson is corrected only by a branch administrator or the administrator
    if actor.can("attendance", "edit_past") and actor.can("students", "archive") and t >= lesson.starts_at - timedelta(minutes=15):
        if actor.scope("attendance", "edit_past") == NETWORK or lesson.branch_id in actor.branch_ids:
            return True, not in_window or lesson.attendance_marked_at is not None
    return False, False


@router.get("/lessons/{lesson_id}/attendance", response_model=Roster)
async def roster(lesson_id: int, db: DB, actor: Actor = require("attendance", "view")) -> Roster:
    lesson = await _get_lesson(db, actor, lesson_id)
    marks = {(a.student_id, a.lead_id): a for a in await db.scalars(select(Attendance).where(Attendance.lesson_id == lesson.id))}
    d = local(lesson.starts_at).date()
    rows: list[RosterRow] = []
    if lesson.group_id:
        students = list(await db.scalars(
            select(Student).join(GroupMember, GroupMember.student_id == Student.id)
            .where(GroupMember.group_id == lesson.group_id, GroupMember.joined_on <= d,
                   or_(GroupMember.left_on.is_(None), GroupMember.left_on > d)).order_by(Student.full_name)))
    elif lesson.is_support:
        students = list(await db.scalars(select(Student).join(LessonStudent, LessonStudent.student_id == Student.id)
                                         .where(LessonStudent.lesson_id == lesson.id).order_by(Student.full_name)))
    else:
        students = [await db.get(Student, lesson.student_id)] if lesson.student_id else []
    seen = set()
    for s in students:
        seen.add(s.id)
        a = marks.get((s.id, None))
        rows.append(RosterRow(student_id=s.id, lead_id=None, full_name=s.full_name, is_trial=False,
                              status=a.status if a else None, grade=a.grade if a else None, comment=a.comment if a else None,
                              stars=a.stars if a else 0, lessons_left=s.lessons_left, frozen=await is_frozen_on(db, s.id, d),
                              blocked=s.access_blocked_at is not None))
    for (sid, lid), a in marks.items():
        if sid and sid not in seen:  # student who left the group after being marked
            s = await db.get(Student, sid)
            rows.append(RosterRow(student_id=sid, lead_id=None, full_name=s.full_name, is_trial=False, status=a.status,
                                  grade=a.grade, comment=a.comment, stars=a.stars, lessons_left=s.lessons_left))
    from app.modules.work import trial_level

    for lead in await db.scalars(select(Lead).where(Lead.trial_lesson_id == lesson.id, Lead.archived_at.is_(None))):
        a = marks.get((None, lead.id))
        tt = await trial_level.for_lesson(db, lead.id, lesson.id)
        tx = (tt.extra if tt else None) or {}
        rows.append(RosterRow(student_id=None, lead_id=lead.id, full_name=lead.full_name, is_trial=True,
                              status=a.status if a else None, grade=None, comment=a.comment if a else None, stars=0,
                              lessons_left=None, trial_level_id=tx.get("level_id"), trial_note=tx.get("text")))
    if _no_balance(actor):
        for row in rows:
            row.lessons_left = None
    can_edit, needs_reason = await _edit_rights(db, actor, lesson)
    return Roster(lesson=(await _lesson_outs(db, [lesson], guess=sees_plan(actor)))[0], can_edit=can_edit, needs_reason=needs_reason, rows=rows,
                  plan=plan.numbered(await plan.items(db, lesson.level_id)) if plan.plannable(lesson) else [],
                  plan_required=await _plan_required(db, lesson),
                  pay=await _pay_info(db, lesson) if actor.can("students", "archive") else None,
                  can_plan_topic=await _club(db, lesson) and await _may_plan_topic(db, actor))


async def _plan_required(db, lesson: Lesson) -> bool:
    """Duo and individual lessons do not follow the level's plan lesson by lesson: the teacher may pick a plan
    lesson there, but does not have to. An ordinary group must."""
    if not lesson.group_id:
        return False
    return await db.scalar(select(Group.kind).where(Group.id == lesson.group_id)) == "group"


class MarkIn(In):
    student_id: int | None = None
    lead_id: int | None = None
    status: str = Field(max_length=255)
    grade: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)
    stars: int = Field(default=0, ge=0, le=5)
    trial_level_id: int | None = Field(default=None, ge=1)
    trial_note: str | None = Field(default=None, max_length=2000)


class MarksIn(In):
    marks: list[MarkIn]
    reason: str | None = Field(default=None, max_length=255)
    topic: str | None = Field(default=None, max_length=255)
    plan_item_id: int | None = Field(default=None, ge=1)
    on_plan: bool | None = None  # Speaking Club: was the methodist's topic done
    off_plan_note: str | None = Field(default=None, max_length=500)


async def _club(db, lesson: Lesson) -> bool:
    return bool(lesson.group_id) and await db.scalar(select(Group.kind).where(Group.id == lesson.group_id)) == "club"


async def _may_plan_topic(db, actor: Actor) -> bool:
    return actor.can("students", "archive") or await retention.is_methodist(db, actor.id)


class PlanTopicIn(In):
    topic: str | None = Field(default=None, max_length=255)


@router.put("/lessons/{lesson_id}/plan-topic", response_model=LessonOut)
async def set_plan_topic(lesson_id: int, body: PlanTopicIn, db: DB, actor: Actor = require("schedule", "view")) -> LessonOut:
    """Owner, 14.12.2026: the methodist writes the topic of a Speaking Club lesson beforehand."""
    lesson = await _get_lesson(db, actor, lesson_id)
    if not await _club(db, lesson):
        raise bad_request("Тема по плану задаётся для Speaking Club")
    if not await _may_plan_topic(db, actor):
        raise forbidden("Тему по плану задаёт методист или администратор")
    before = lesson.plan_topic
    lesson.plan_topic = (body.topic or "").strip() or None
    await write_audit(db, actor_id=actor.id, action="lesson.plan_topic", entity="lesson", entity_id=lesson.id,
                      branch_id=lesson.branch_id, ip=actor.ip, before={"plan_topic": before}, after={"plan_topic": lesson.plan_topic})
    await db.commit()
    return (await _lesson_outs(db, [lesson]))[0]


MISSED = (AttendanceStatus.ABSENT, AttendanceStatus.EXCUSED)


async def _two_absences(db: DB, s: Student, lesson: Lesson, group: Group | None, actor_id: int) -> None:
    """The student missed this lesson and the one before it → a task for the methodist to call the parents."""
    same = (Lesson.group_id == lesson.group_id) if lesson.group_id else (Lesson.student_id == s.id)
    last = (await db.execute(
        select(Attendance.status, Lesson.starts_at).join(Lesson, Lesson.id == Attendance.lesson_id)
        .where(Attendance.student_id == s.id, same, Lesson.status != LessonStatus.CANCELLED,
               Lesson.starts_at <= lesson.starts_at).order_by(Lesson.starts_at.desc()).limit(2))).all()
    # Only absences without a good reason count: «отпросился» is agreed in advance and nobody is alerted.
    if len(last) < 2 or any(st != AttendanceStatus.ABSENT for st, _ in last):
        # Owner, 28.11.2026: the first absence without a reason is the teacher's to find out; the task is closed with
        # the reason written. A second one in a row goes to the methodist and the branch admin instead (below).
        if lesson.teacher_id and last and last[0][0] == AttendanceStatus.ABSENT:
            await retention.follow_up(
                db, s, "absence1", f"Узнать причину пропуска: {s.full_name}",
                f"Ученик не был на уроке {local(lesson.starts_at):%d.%m}" + (f", группа «{group.name}»" if group else "")
                + ". Узнайте у ученика причину и напишите её, когда закрываете задачу.", actor_id, who=[lesson.teacher_id])
        return
    days = " и ".join(f"{local(at):%d.%m}" for _, at in reversed(last))
    await retention.follow_up(
        db, s, "absence2", f"Связаться с родителями: {s.full_name} пропустил 2 урока подряд",
        f"Ученик не был на двух уроках подряд ({days})" + (f", группа «{group.name}»" if group else "")
        + ". Свяжитесь с родителями или учеником, узнайте причину и напишите результат в комментарии к задаче.",
        actor_id, who=sorted(set(await retention.methodists(db, s.branch_id)) | set(await retention.branch_admins(db, s.branch_id))))


async def trial_counts_in_n(db, lesson: Lesson) -> bool:
    """Owner, 30.11.2026: from 01.11.2026 a trial visitor never adds to the teacher's pay, whatever the setting says."""
    from app.services.payroll import TRIAL_UNPAID_FROM
    return local(lesson.starts_at).date() < TRIAL_UNPAID_FROM and bool(await setting(db, "trial_counts_in_n"))


async def accrue_for_lesson(db, lesson: Lesson, actor_id: int | None, chain: bool = True) -> int:
    """Teacher pay of a held lesson from its marks. N = present + late (+ trial visitors if configured)."""
    group = await db.get(Group, lesson.group_id) if lesson.group_id else None
    trial_counts = await trial_counts_in_n(db, lesson)
    n = sum(1 for x in await db.scalars(select(Attendance).where(Attendance.lesson_id == lesson.id))
            if x.status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE) and (x.student_id or trial_counts))
    await accrue_lesson(db, teacher_id=lesson.actual_teacher_id or lesson.teacher_id, lesson_id=lesson.id, n=n,
                        on=local(lesson.starts_at).date(), branch_id=lesson.branch_id,
                        group_name=group.name if group else ("Support" + (f" «{lesson.topic}»" if lesson.topic else "")) if lesson.is_support else "индивидуально",
                        actor_id=actor_id, kind="support" if lesson.is_support else group.kind if group else "individual")
    if chain and group is not None and group.kind == "individual":
        # the first miss in a row pays, the next does not: a changed mark here moves the pay of the lesson after it
        nxt = await db.scalar(select(Lesson).where(
            Lesson.group_id == group.id, Lesson.starts_at > lesson.starts_at, Lesson.status != LessonStatus.CANCELLED,
            Lesson.attendance_marked_at.is_not(None), Lesson.is_support.is_(False)).order_by(Lesson.starts_at).limit(1))
        if nxt is not None:
            await db.flush()
            await accrue_for_lesson(db, nxt, actor_id, chain=False)
    return n


class PayFixIn(BaseModel):
    amount: int | None = Field(None, ge=0, le=1_000_000)  # None = give the lesson back to the automatic count
    reason: str = Field(min_length=3, max_length=255)


async def _pay_info(db, lesson: Lesson) -> dict | None:
    """The teacher's pay of a held lesson and its corrections, for the administrators."""
    from app.models import Accrual, AuditLog

    a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Accrual.ref_id == lesson.id))
    if a is None:
        return None
    logs = list(await db.scalars(select(AuditLog).where(AuditLog.entity == "lesson", AuditLog.entity_id == lesson.id,
                                                        AuditLog.action.in_(("lesson.pay_fix", "attendance.fix"))).order_by(AuditLog.id.desc()).limit(30)))
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({x.actor_id for x in logs} | {a.user_id})))).all())
    return {"amount": a.amount, "teacher": names.get(a.user_id), "description": a.description, "fixed": a.fixed_at is not None,
            "locked": await period_locked(db, a.period, a.branch_id),
            "history": [{"at": x.at, "by": names.get(x.actor_id), "kind": "pay" if x.action == "lesson.pay_fix" else "marks", "reason": x.note,
                         "before": (x.before or {}).get("amount"), "after": (x.after or {}).get("amount")} for x in logs]}


@router.put("/lessons/{lesson_id}/pay")
async def fix_pay(lesson_id: int, body: PayFixIn, db: DB, actor: Actor = require("students", "archive")) -> dict:
    """Owner, 30.11.2026: a branch administrator or the administrator sets the teacher's pay of a held lesson by hand,
    always with a reason; every correction stays in the history."""
    from app.models import Accrual

    lesson = await _get_lesson(db, actor, lesson_id)
    actor.ensure_branch("students", "archive", lesson.branch_id)
    a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_type == "lesson", Accrual.ref_id == lesson.id))
    if a is None:
        raise bad_request("За этот урок оплата учителю ещё не начислена: сначала отметьте посещаемость")
    if await period_locked(db, a.period, a.branch_id):
        raise conflict("Зарплата за этот месяц уже утверждена")
    before = a.amount
    if body.amount is None:
        a.fixed_by = a.fixed_at = a.fixed_reason = None
        await db.flush()
        await accrue_for_lesson(db, lesson, actor.id, chain=False)
    else:
        a.amount, a.fixed_by, a.fixed_at, a.fixed_reason = body.amount, actor.id, now(), body.reason.strip()
        if "исправлено" not in a.description:
            a.description = f"{a.description} (исправлено)"[:255]
    await db.flush()
    await db.refresh(a)
    await write_audit(db, actor_id=actor.id, action="lesson.pay_fix", entity="lesson", entity_id=lesson.id, branch_id=lesson.branch_id,
                      ip=actor.ip, before={"amount": before}, after={"amount": a.amount, "auto": body.amount is None}, note=body.reason.strip())
    await db.commit()
    return await _pay_info(db, lesson)


def _charged(status: str, charge_absent: bool, charge_late: bool) -> bool:
    return status == AttendanceStatus.PRESENT or (status == AttendanceStatus.LATE and charge_late) or (
        status == AttendanceStatus.ABSENT and charge_absent)


@router.put("/lessons/{lesson_id}/attendance", response_model=Roster)
async def mark(lesson_id: int, body: MarksIn, db: DB, actor: Actor = require("attendance", "view")) -> Roster:
    lesson = await _get_lesson(db, actor, lesson_id)
    if lesson.status == LessonStatus.CANCELLED:
        raise bad_request("Урок отменён")
    can_edit, needs_reason = await _edit_rights(db, actor, lesson)
    if not can_edit:
        raise forbidden("Отметка закрыта: исправить может администратор с указанием причины")
    if needs_reason and not body.reason:
        raise bad_request("Укажите причину исправления")
    # Owner, 05.12.2026: no attendance without the description of the lesson (what was done, why not by the plan).
    # Owner, 22.12.2026: when nobody came (an individual student cancelled or did not come) nothing was done: no description.
    nobody = bool(body.marks) and not any(m.status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE) for m in body.marks)
    if not needs_reason and not lesson.is_support and not nobody and len((body.topic or lesson.topic or "").strip()) < 3:
        raise bad_request("Напишите описание урока")
    club = await _club(db, lesson)
    if club and lesson.plan_topic and not needs_reason:
        # Owner, 14.12.2026: after a Speaking Club the speaker says whether the methodist's topic was done, and why not
        if body.on_plan is None and lesson.on_plan is None:
            raise bad_request("Отметьте, прошли ли тему по плану")
        if body.on_plan is False and len((body.off_plan_note or "").strip()) < 5:
            raise bad_request("Напишите, почему тема не по плану")
    if club and body.on_plan is not None:
        lesson.on_plan = body.on_plan
        lesson.off_plan_note = None if body.on_plan else (body.off_plan_note or "").strip() or None
    charge_absent = bool(await setting(db, "charge_unexcused_absence"))
    charge_late = bool(await setting(db, "charge_late"))
    trial_counts = await trial_counts_in_n(db, lesson)
    group = await db.get(Group, lesson.group_id) if lesson.group_id else None
    loc = local(lesson.starts_at)
    if lesson.group_id and lesson.attendance_marked_at is None and lesson.rule_id and not lesson.moved_from_id and not lesson.is_support:
        # One lesson of a group a day is marked once. A second schedule lesson on a day already marked is a
        # duplicate (students would be charged twice, the teacher paid twice); a moved or hand-made lesson is not.
        twin = await db.scalar(select(Lesson).where(
            Lesson.group_id == lesson.group_id, Lesson.id != lesson.id, Lesson.status != LessonStatus.CANCELLED,
            Lesson.attendance_marked_at.is_not(None), Lesson.is_support.is_(False),
            # a lesson moved to this day (or added by hand) is a real second lesson: both are marked
            Lesson.rule_id.is_not(None), Lesson.moved_from_id.is_(None),
            Lesson.starts_at >= at_local(loc.date(), time(0)), Lesson.starts_at < at_local(loc.date() + timedelta(days=1), time(0))).limit(1))
        if twin is not None:
            raise conflict(f"У группы в этот день уже отмечен урок в {local(twin.starts_at):%H:%M}. Второй раз отметить нельзя: "
                           "это дубликат урока, отмените его.")
    if lesson.attendance_marked_at is None and lesson.id in await _frozen_lessons(db, [lesson]):
        raise conflict("Ученик на заморозке: посещаемость этого урока закрыта.")
    # The level has a plan: the teacher says which lesson of it was taught. Required, once picked it stays.
    plan_row = None
    if plan.plannable(lesson):
        rows = await plan.items(db, lesson.level_id)
        if rows:
            plan_row = next((r for r in rows if r.id == body.plan_item_id), None)
            if body.plan_item_id and plan_row is None:
                raise bad_request("Этого урока нет в плане уровня")
            if plan_row is None and lesson.plan_item_id is None and not nobody and await _plan_required(db, lesson):
                raise bad_request("Выберите, какой урок по плану проведён")
    rows_now = (await roster(lesson.id, db, actor)).rows
    allowed_students = {r.student_id for r in rows_now if r.student_id}
    if not needs_reason:
        # Owner, 04.12.2026: the lesson is saved only with a mark for every student of the list (a frozen one has none).
        sent = {(m.student_id, m.lead_id) for m in body.marks}
        missing = [r for r in rows_now if not r.status and not r.frozen and (r.student_id, r.lead_id) not in sent]
        if missing:
            raise bad_request(f"Отметьте всех учеников: без отметки {len(missing)} ({', '.join(r.full_name for r in missing[:3])}"
                              + ("…" if len(missing) > 3 else "") + ")")
    allowed_leads = set((await db.scalars(select(Lead.id).where(Lead.trial_lesson_id == lesson.id))).all())
    # Owner, 23.12.2026: a trial visitor who came is saved only with the level and a description of it.
    from app.modules.work import trial_level

    verdicts: dict[int, tuple] = {}
    for m in body.marks:
        if not m.lead_id or m.lead_id not in allowed_leads or m.status not in (AttendanceStatus.PRESENT, AttendanceStatus.LATE):
            continue
        done = await trial_level.for_lesson(db, m.lead_id, lesson.id)
        if done is not None and (done.extra or {}).get("stage") != "teacher":
            continue  # the verdict was already given
        name = (await db.get(Lead, m.lead_id)).full_name
        lvl = await db.get(Level, m.trial_level_id) if m.trial_level_id else None
        if lvl is None:
            raise bad_request(f"Пробный {name}: выберите уровень")
        if len((m.trial_note or "").strip()) < 10:
            raise bad_request(f"Пробный {name}: опишите уровень подробнее (не меньше 10 знаков)")
        verdicts[m.lead_id] = (lvl, m.trial_note.strip())
    changes = []
    excused_touched: set[int] = set()
    for m in body.marks:
        if m.status not in AttendanceStatus.ALL:
            raise bad_request(f"Неизвестный статус {m.status}")
        if (m.student_id is None) == (m.lead_id is None):
            raise bad_request("Укажите ученика или пробного")
        if m.student_id and m.student_id not in allowed_students:
            raise bad_request("Ученик не из этого урока")
        if m.lead_id and m.lead_id not in allowed_leads:
            raise bad_request("Пробный не записан на этот урок")
        a = await db.scalar(select(Attendance).where(Attendance.lesson_id == lesson.id,
                                                     Attendance.student_id == m.student_id if m.student_id else Attendance.lead_id == m.lead_id))
        old_status = a.status if a else None
        if a is None:
            a = Attendance(lesson_id=lesson.id, student_id=m.student_id, lead_id=m.lead_id, status=m.status, marked_by=actor.id)
            db.add(a)
        a.status, a.grade, a.comment, a.marked_by = m.status, m.grade, m.comment, actor.id
        if m.student_id:
            s = await db.get(Student, m.student_id)
            if lesson.is_support or await is_frozen_on(db, s.id, loc.date()):
                want = False  # a support (make-up) lesson is free; ТЗ 5.3: frozen students are not charged
            else:
                want = _charged(m.status, charge_absent, charge_late)
            star_delta = m.stars - a.stars
            a.stars = m.stars
            s.stars += star_delta
            if AttendanceStatus.EXCUSED in (m.status, old_status) and not lesson.is_support:
                excused_touched.add(s.id)  # one free excused absence a month: settled for the whole month below
            if m.status == AttendanceStatus.EXCUSED and a.charged and loc.date() >= absences.RULE_FROM and not lesson.is_support:
                want = True  # stays as it is until the month is settled below (no refund-and-charge-again lines)
            if want != a.charged:
                await bal.apply(db, s, "lesson", lessons=-1 if want else 1, price=s.balance_lesson_price,
                                ref=("attendance", lesson.id), actor_id=actor.id, counts_as_done=True,
                                note=f"{'Урок' if want else 'Возврат урока'} {loc:%d.%m %H:%M}")
                a.charged = want
            if m.status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE):
                s.last_visit_at = max(s.last_visit_at or lesson.starts_at, lesson.starts_at)
                await award_auto(db, s.id, "attendance", ("lesson", lesson.id), "Посещение урока")
            if old_status != m.status and not lesson.is_support:
                variables = {"time": f"{loc:%H:%M}", "group": group.name if group else ""}
                if m.status == AttendanceStatus.ABSENT:
                    await notify_guardians(db, s, "absence", variables, ref=("attendance", lesson.id))
                if m.status == AttendanceStatus.ABSENT and not await is_frozen_on(db, s.id, loc.date()):
                    await db.flush()
                    await _two_absences(db, s, lesson, group, actor.id)
                elif m.status == AttendanceStatus.PRESENT and await setting(db, "notify_present"):
                    await notify_guardians(db, s, "present", variables, ref=("attendance", lesson.id))
                elif m.status == AttendanceStatus.LATE and await setting(db, "notify_late"):
                    await notify_guardians(db, s, "late", variables, ref=("attendance", lesson.id))
                low = int(await setting(db, "low_balance_lessons") or 2)
                if a.charged and s.lessons_left == low:
                    await notify_guardians(db, s, "pay_reminder", {"left": s.lessons_left}, ref=("low_balance", lesson.id))
        else:
            lead = await db.get(Lead, m.lead_id)
            if m.status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE):
                await crm.on_trial_attended(db, lead, lesson, actor.id)
                if lead.id in verdicts:
                    await db.flush()
                    t = await trial_level.for_lesson(db, lead.id, lesson.id)
                    if t is not None and (t.extra or {}).get("stage") == "teacher":
                        await trial_level.submit(db, t, actor.id, *verdicts[lead.id])
        if old_status != m.status:
            changes.append({"student_id": m.student_id, "lead_id": m.lead_id, "from": old_status, "to": m.status})
    await db.flush()
    # The first excused absence of the month is free, the next ones are charged; a change here can move the free
    # one to another lesson of the month, whose teacher pay (individual lesson) then follows.
    other_lessons: set[int] = set()
    for sid in excused_touched:
        other_lessons.update(await absences.rebalance_excused(db, await db.get(Student, sid), loc.date(), actor.id))
    first_mark = lesson.attendance_marked_at is None
    lesson.status = LessonStatus.DONE
    lesson.attendance_marked_at = lesson.attendance_marked_at or now()
    if body.topic:
        lesson.topic = body.topic
    await db.flush()
    if plan_row is not None and lesson.plan_item_id != plan_row.id:
        lesson.plan_item_id = plan_row.id
        await _test_ahead(db, lesson, group, plan_row)
    # Lesson held → teacher pay.
    n = await accrue_for_lesson(db, lesson, actor.id)
    for lid in other_lessons - {lesson.id}:
        other = await db.get(Lesson, lid)
        if other is not None and other.attendance_marked_at is not None:
            await accrue_for_lesson(db, other, actor.id)
    await write_audit(db, actor_id=actor.id, action="attendance.mark" if first_mark and not needs_reason else "attendance.fix",
                      entity="lesson", entity_id=lesson.id, branch_id=lesson.branch_id, ip=actor.ip,
                      after={"changes": changes, "n": n}, note=body.reason)
    await db.commit()
    return await roster(lesson.id, db, actor)


# ---------- homework ----------
class HomeworkIn(In):
    title: str = Field(min_length=2, max_length=255)
    body: str | None = Field(default=None, max_length=8000)
    due_at: datetime | None = None
    lesson_id: int | None = None


class HomeworkOut(ORM):
    id: int
    group_id: int
    lesson_id: int | None
    title: str
    body: str | None
    due_at: datetime | None
    created_at: datetime
    submitted: int = 0
    checked: int = 0
    vocab: list[dict] = []


@router.get("/groups/{group_id}/homework", response_model=list[HomeworkOut])
async def list_homework(group_id: int, db: DB, actor: Actor = require("homework", "view")) -> list[HomeworkOut]:
    g = await _get_group(db, actor, group_id)
    out = []
    for h in await db.scalars(select(Homework).where(Homework.group_id == g.id, Homework.archived_at.is_(None))
                              .order_by(Homework.id.desc()).limit(100)):
        o = HomeworkOut.model_validate(h)
        subs = list(await db.scalars(select(HomeworkSubmission.status).where(HomeworkSubmission.homework_id == h.id)))
        o.submitted, o.checked = len(subs), sum(1 for x in subs if x == "checked")
        out.append(o)
    from app.modules import vocab

    words = await vocab.of_homework(db, [o.id for o in out])
    for o in out:
        o.vocab = [vocab.brief(t) for t in words.get(o.id, [])]
    return out


@router.post("/groups/{group_id}/homework", response_model=HomeworkOut, status_code=201)
async def add_homework(group_id: int, body: HomeworkIn, db: DB, actor: Actor = require("homework", "manage")) -> HomeworkOut:
    g = await _get_group(db, actor, group_id)
    if actor.scope("homework", "manage") == OWN and g.teacher_id != actor.id:
        raise forbidden()
    h = Homework(group_id=g.id, created_by=actor.id, **body.model_dump())
    db.add(h)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="homework.create", entity="homework", entity_id=h.id, branch_id=g.branch_id, ip=actor.ip)
    await db.commit()
    return HomeworkOut.model_validate(h)


class HomeworkPatch(In):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    body: str | None = Field(default=None, max_length=8000)
    due_at: datetime | None = None
    lesson_id: int | None = None


async def _homework_for(db: DB, actor: Actor, homework_id: int, action: str) -> tuple[Homework, Group]:
    h = await db.get(Homework, homework_id)
    if h is None or h.archived_at:
        raise not_found("Задание")
    g = await _get_group(db, actor, h.group_id)
    if actor.scope("homework", action) == OWN and g.teacher_id != actor.id:
        raise not_found("Задание")
    return h, g


@router.get("/homework/{homework_id}/submissions")
async def submissions(homework_id: int, db: DB, actor: Actor = require("homework", "view")) -> list[dict]:
    """One row per active member: the teacher sees who handed in what."""
    h, g = await _homework_for(db, actor, homework_id, "view")
    rows = (await db.execute(
        select(Student.id, Student.full_name, HomeworkSubmission).join(GroupMember, GroupMember.student_id == Student.id)
        .outerjoin(HomeworkSubmission, (HomeworkSubmission.homework_id == h.id) & (HomeworkSubmission.student_id == Student.id))
        .where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None)).order_by(Student.full_name))).all()
    from app.services import files

    return [{"student_id": sid, "full_name": name, "status": sub.status if sub else "assigned",
             "answer": sub.answer if sub else None, "file_url": files.signed_url(sub.file_url) if sub else None,
             "grade": sub.grade if sub else None, "teacher_comment": sub.teacher_comment if sub else None,
             "submitted_at": sub.updated_at if sub else None} for sid, name, sub in rows]


@router.patch("/homework/{homework_id}", response_model=HomeworkOut)
async def edit_homework(homework_id: int, body: HomeworkPatch, db: DB, actor: Actor = require("homework", "manage")) -> HomeworkOut:
    h, g = await _homework_for(db, actor, homework_id, "manage")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(h, k, v)
    await write_audit(db, actor_id=actor.id, action="homework.update", entity="homework", entity_id=h.id, branch_id=g.branch_id,
                      ip=actor.ip, after=body.model_dump(mode="json", exclude_unset=True))
    await db.commit()
    return HomeworkOut.model_validate(h)


@router.post("/homework/{homework_id}/archive", status_code=204)
async def archive_homework(homework_id: int, db: DB, actor: Actor = require("homework", "manage")) -> None:
    h, g = await _homework_for(db, actor, homework_id, "manage")
    h.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="homework.archive", entity="homework", entity_id=h.id, branch_id=g.branch_id,
                      ip=actor.ip)
    await db.commit()


class CheckIn(In):
    grade: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


@router.put("/homework/{homework_id}/submissions/{student_id}", status_code=204)
async def check_submission(homework_id: int, student_id: int, body: CheckIn, db: DB,
                           actor: Actor = require("homework", "manage")) -> None:
    h = await db.get(Homework, homework_id)
    if h is None:
        raise not_found("Задание")
    g = await _get_group(db, actor, h.group_id)
    if actor.scope("homework", "manage") == OWN and g.teacher_id != actor.id:
        raise forbidden()
    if not await db.scalar(select(GroupMember.id).where(GroupMember.group_id == g.id, GroupMember.student_id == student_id)):
        raise not_found("Ученик в группе")
    sub = await db.scalar(select(HomeworkSubmission).where(HomeworkSubmission.homework_id == h.id,
                                                           HomeworkSubmission.student_id == student_id))
    if sub is None:
        sub = HomeworkSubmission(homework_id=h.id, student_id=student_id)
        db.add(sub)
    sub.status, sub.grade, sub.teacher_comment = "checked", body.grade, body.comment
    await award_auto(db, student_id, "homework", ("homework", h.id), "Домашнее задание")
    await db.commit()
