"""A group finished by mistake comes back (owner, 02.12.2026): the reverse of «Завершить группу».

The group leaves the archive, its schedule runs on, the lessons the closing cancelled are planned again (unless the
room or the teacher is taken by now) and the students the closing took out are members again — except those who
are in another group already or are no longer active. Preview changes nothing."""
from datetime import date, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.models import AuditLog, Group, GroupMember, Lesson, ScheduleRule, Student
from app.models.learning import LessonStatus
from app.modules.academics import schedule as sched
from app.services.clock import at_local, local

CLOSED = "Группа закрыта"


async def restore(db: AsyncSession, group_id: int, commit: bool, actor_id: int | None = None) -> dict:
    g = await db.get(Group, group_id)
    if g is None or g.archived_at is None:
        return {"ok": False, "error": "Группа не в архиве"}
    log = await db.scalar(select(AuditLog).where(AuditLog.entity == "group", AuditLog.entity_id == g.id,
                                                 AuditLog.action == "group.archive").order_by(AuditLog.id.desc()).limit(1))
    if log is None or not (log.after or {}).get("finished_on"):
        return {"ok": False, "error": "В журнале нет записи о завершении группы"}
    fin = date.fromisoformat(log.after["finished_on"])
    closed_day = local(log.at).date()
    end = fin if fin == closed_day else fin + timedelta(days=1)  # the left_on the closing wrote
    out = {"ok": True, "group": g.name, "finished_on": fin.isoformat(), "members": [], "members_skipped": [], "rules": 0,
           "lessons": 0, "lessons_skipped": [], "applied": commit}
    g.archived_at, g.status = None, "active"
    for m in await db.scalars(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.left_on == end)):
        s = await db.get(Student, m.student_id)
        other = await db.scalar(
            select(Group.name).join(GroupMember, GroupMember.group_id == Group.id)
            .where(GroupMember.student_id == m.student_id, GroupMember.group_id != g.id, GroupMember.left_on.is_(None),
                   Group.archived_at.is_(None), Group.kind == g.kind).limit(1))
        if s is None or s.archived_at is not None or s.status != "active":
            out["members_skipped"].append(f"{s.full_name if s else m.student_id}: статус {s.status if s else '—'}")
        elif other:
            out["members_skipped"].append(f"{s.full_name}: уже в группе {other}")
        else:
            m.left_on = None
            out["members"].append(s.full_name)
    for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id, ScheduleRule.valid_to == fin,
                                                         ScheduleRule.archived_at.is_(None))):
        r.valid_to = None
        out["rules"] += 1
    await db.flush()
    cut = at_local(fin + timedelta(days=1), time(0)) if fin < closed_day else log.at
    for lesson in await db.scalars(select(Lesson).where(
            Lesson.group_id == g.id, Lesson.status == LessonStatus.CANCELLED, Lesson.cancel_reason == CLOSED,
            Lesson.starts_at >= cut).order_by(Lesson.starts_at)):
        busy = await sched.conflicts(db, room_id=lesson.room_id, teacher_id=lesson.actual_teacher_id or lesson.teacher_id,
                                     starts_at=lesson.starts_at, ends_at=lesson.ends_at, exclude_id=lesson.id)
        if busy:
            out["lessons_skipped"].append(f"{local(lesson.starts_at):%d.%m %H:%M}: {busy[0]}")
            continue
        lesson.status, lesson.cancel_reason = LessonStatus.PLANNED, None
        out["lessons"] += 1
        await db.flush()
    if commit:
        await write_audit(db, actor_id=actor_id, action="group.restore", entity="group", entity_id=g.id, branch_id=g.branch_id,
                          after={"members": len(out["members"]), "lessons": out["lessons"], "rules": out["rules"]},
                          note="Группа возвращена из завершённых")
        await db.commit()
    else:
        await db.rollback()
    return out


async def by_name(db: AsyncSession, name: str, commit: bool) -> dict:
    rows = list(await db.scalars(select(Group).where(Group.name.ilike(name.strip()), Group.archived_at.is_not(None))))
    if len(rows) != 1:
        return {"ok": False, "error": f"Завершённых групп с названием «{name}»: {len(rows)}"}
    return await restore(db, rows[0].id, commit)
