"""«Изменить уровень» (owner, 17.12.2026): after the final test the methodist moves the group to the next level from
a date; the students who do not go on are taken out of the group. The level before is «закончен» the day before, and
every student who was in the group that day has it finished (with the certificate when the final was passed)."""
from datetime import date, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Certificate, Group, GroupLevel, GroupMember, Lesson, Level, Student, Task
from app.models.learning import LessonStatus
from app.models.work import TaskStatus
from app.services.clock import at_local, now, today

AUTO_KIND = "level_up"


async def _current(db: AsyncSession, g: Group, level_id: int | None) -> GroupLevel | None:
    row = await db.scalar(select(GroupLevel).where(GroupLevel.group_id == g.id, GroupLevel.finished_on.is_(None))
                          .order_by(GroupLevel.id.desc()).limit(1))
    if row is None and level_id:
        row = GroupLevel(group_id=g.id, level_id=level_id, started_on=g.starts_on)
        db.add(row)
        await db.flush()
    return row


async def level_up(db: AsyncSession, g: Group, from_level: int, to_level: int, on: date, remove: set[int],
                   actor_id: int | None) -> dict:
    """The group goes from `from_level` to `to_level` on `on`. Returns what was done."""
    from app.services import chats

    if from_level == to_level:
        raise ValueError("Выберите другой уровень")
    cur = await _current(db, g, from_level)
    if cur.level_id != from_level:  # the history says another level: start the row of the level being finished
        cur.finished_on = cur.finished_on or on - timedelta(days=1)
        cur = GroupLevel(group_id=g.id, level_id=from_level, started_on=None)
        db.add(cur)
    cur.finished_on = on - timedelta(days=1)
    db.add(GroupLevel(group_id=g.id, level_id=to_level, started_on=on, created_by=actor_id))
    g.level_id = to_level
    out = {"group": g.name, "from": from_level, "to": to_level, "on": on.isoformat(), "removed": 0, "students": 0, "lessons": 0}
    for m in await db.scalars(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None))):
        s = await db.get(Student, m.student_id)
        if m.student_id in remove:
            m.left_on = max(on, m.joined_on)
            if s is not None:
                await chats.sync_student_in_group_chat(db, g, s, False)
            out["removed"] += 1
            continue
        if s is not None and s.level_id in (None, from_level):
            s.level_id = to_level
            out["students"] += 1
    start = at_local(on, time(0, 0))
    for lesson in await db.scalars(select(Lesson).where(Lesson.group_id == g.id, Lesson.status != LessonStatus.CANCELLED,
                                                        Lesson.is_support.is_(False))):
        # a lesson already marked keeps the level and the plan topic it was taught with (and its pay)
        if lesson.attendance_marked_at is not None:
            continue
        want = to_level if lesson.starts_at >= start else from_level
        if lesson.level_id != want and lesson.level_id in (None, from_level, to_level):
            lesson.level_id = want
            if lesson.plan_item_id is not None:
                lesson.plan_item_id = None
            out["lessons"] += 1
    for t in await db.scalars(select(Task).where(Task.auto_kind == AUTO_KIND, Task.link_type == "group", Task.link_id == g.id,
                                                 Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED)))):
        t.status, t.done_at = TaskStatus.DONE, now()
    await db.flush()
    return out


async def history(db: AsyncSession, g: Group) -> list[dict]:
    rows = list(await db.scalars(select(GroupLevel).where(GroupLevel.group_id == g.id).order_by(GroupLevel.id)))
    if not rows and g.level_id:
        rows = [GroupLevel(group_id=g.id, level_id=g.level_id, started_on=g.starts_on)]
    names = dict((await db.execute(select(Level.id, Level.name))).all())
    out = []
    for r in rows:
        x = {"level_id": r.level_id, "level": names.get(r.level_id), "started_on": r.started_on, "finished_on": r.finished_on,
             "students": 0, "certificates": 0}
        if r.finished_on:
            ids = await members_on(db, g.id, r.finished_on)
            x["students"] = len(ids)
            x["certificates"] = len(list(await db.scalars(select(Certificate.id).where(
                Certificate.student_id.in_(ids or {0}), Certificate.level_id == r.level_id, Certificate.revoked_at.is_(None)))))
        out.append(x)
    return out


async def members_on(db: AsyncSession, group_id: int, day: date) -> list[int]:
    return list(await db.scalars(select(GroupMember.student_id).where(
        GroupMember.group_id == group_id, GroupMember.joined_on <= day,
        or_(GroupMember.left_on.is_(None), GroupMember.left_on > day))))


async def student_levels(db: AsyncSession, student_id: int) -> list[dict]:
    """The levels a student finished with a group: the level, the group, the day, the certificate if there is one."""
    rows = (await db.execute(select(GroupLevel, Group.name, Level.name).join(Group, Group.id == GroupLevel.group_id)
                             .join(Level, Level.id == GroupLevel.level_id)
                             .join(GroupMember, GroupMember.group_id == GroupLevel.group_id)
                             .where(GroupLevel.finished_on.is_not(None), GroupMember.student_id == student_id,
                                    GroupMember.joined_on <= GroupLevel.finished_on,
                                    or_(GroupMember.left_on.is_(None), GroupMember.left_on > GroupLevel.finished_on))
                             .order_by(GroupLevel.finished_on))).all()
    out, seen = [], set()
    for r, gname, lname in rows:
        if (r.group_id, r.level_id) in seen:
            continue
        seen.add((r.group_id, r.level_id))
        cert = await db.scalar(select(Certificate).where(Certificate.student_id == student_id, Certificate.level_id == r.level_id,
                                                         Certificate.revoked_at.is_(None)).limit(1))
        out.append({"level_id": r.level_id, "level": lname, "group_id": r.group_id, "group": gname, "finished_on": r.finished_on,
                    "certificate_id": cert.id if cert else None})
    return out


async def ask_methodist(db: AsyncSession, g: Group, level_name: str, test_day: date | None = None) -> int:
    """After a group's final: one task for the methodist(s) of the branch to move the group on (once per group and level)."""
    from app.models import TaskAssignee
    from app.services import retention
    from app.services.messaging import notify_user

    if await db.scalar(select(Task.id).where(Task.auto_kind == AUTO_KIND, Task.link_type == "group", Task.link_id == g.id,
                                             Task.extra["level_id"].astext == str(g.level_id)).limit(1)):
        return 0
    people = await retention.methodists(db, g.branch_id)
    if not people:
        return 0
    d = test_day or today()
    t = Task(title=f"Группа {g.name} закончила {level_name}: переведите на следующий уровень",
             description="Откройте группу → «Изменить уровень»: следующий уровень, дата начала, уберите тех, кто не продолжает.",
             creator_id=people[0], branch_id=g.branch_id, due_at=at_local(d + timedelta(days=2), time(20, 0)),
             status=TaskStatus.NEW, auto_kind=AUTO_KIND, link_type="group", link_id=g.id, extra={"level_id": g.level_id})
    db.add(t)
    await db.flush()
    for uid in people:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", t.title, link=f"/groups/{g.id}")
    return 1


async def backfill(db: AsyncSession, path: str, commit: bool) -> None:
    """Job group-levels-preview|fix <file> (owner 17.12.2026): lines «group;from level;to level;DD.MM.YYYY» for the groups
    that already went up (often only the level was rewritten by hand). No date = only the task for the methodist."""
    levels = {(x.name or "").strip().lower(): x for x in await db.scalars(select(Level))}
    levels |= {(x.code or "").strip().lower(): x for x in await db.scalars(select(Level)) if x.code}
    for raw in open(path, encoding="utf-8").read().splitlines():
        parts = [p.strip() for p in raw.split(";")]
        if not raw.strip() or raw.startswith("#"):
            continue
        name, src, dst, day = (parts + ["", "", "", ""])[:4]
        g = await db.scalar(select(Group).where(Group.name == name, Group.archived_at.is_(None)))
        a, b = levels.get(src.lower()), levels.get(dst.lower())
        if g is None or a is None:
            print(f"SKIP {raw}: {'нет группы' if g is None else 'нет уровня ' + src}")
            continue
        if not day:
            print(f"{name}: только задача методисту" + (" (создана)" if await ask_methodist(db, g, a.name) else " (уже есть)"))
            continue
        if b is None:
            print(f"SKIP {raw}: нет уровня {dst}")
            continue
        on = date(*reversed([int(x) for x in day.replace(",", ".").split(".")]))
        if await db.scalar(select(GroupLevel.id).where(GroupLevel.group_id == g.id, GroupLevel.level_id == b.id,
                                                       GroupLevel.started_on == on)):
            print(f"{name}: уже записано")
            continue
        was = g.level_id
        r = await level_up(db, g, a.id, b.id, on, set(), None)
        ids = await members_on(db, g.id, on - timedelta(days=1))
        certs = len(list(await db.scalars(select(Certificate.id).where(Certificate.student_id.in_(ids or {0}),
                                                                         Certificate.level_id == a.id, Certificate.revoked_at.is_(None)))))
        print(f"{name}: {a.name} закончен {on - timedelta(days=1):%d.%m.%Y}, {b.name} с {on:%d.%m.%Y}; уровень группы был "
              f"{'уже ' + b.name if was == b.id else a.name if was == a.id else was}; учеников на день: {len(ids)}, "
              f"сертификатов: {certs}; ученикам сменён уровень: {r['students']}; уроков исправлено: {r['lessons']}")
    print("SAVED" if commit else "(preview, nothing saved)")
    await (db.commit() if commit else db.rollback())
