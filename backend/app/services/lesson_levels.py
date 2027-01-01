"""Lessons that kept an old level after the group's level was changed (owner, 02.12.2026): the schedule showed the
wrong level and no lesson plan. Lessons not marked yet are moved to the group's level; marked ones are left alone."""
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Branch, Group, Lesson, Level
from app.models.learning import LessonStatus


async def run(db: AsyncSession, commit: bool) -> str:
    from app.modules.academics.router import sync_lesson_levels

    names = dict((await db.execute(select(Level.id, Level.name))).all())
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    rows = (await db.execute(
        select(Group, Lesson.level_id, func.count()).join(Lesson, Lesson.group_id == Group.id).where(
            Group.archived_at.is_(None), Group.kind != "club", Group.level_id.is_not(None),
            Lesson.status != LessonStatus.CANCELLED, Lesson.is_support.is_(False),
            Lesson.level_id.is_distinct_from(Group.level_id),
            or_(Lesson.attendance_marked_at.is_(None), Lesson.level_id.is_(None)))
        .group_by(Group.id, Lesson.level_id).order_by(Group.branch_id, Group.name))).all()
    lines, total, groups = [], 0, {}
    for g, old, n in rows:
        lines.append(f"{branches.get(g.branch_id, g.branch_id)} | {g.name} (id {g.id}): {n} lessons "
                     f"«{names.get(old, 'без уровня') if old else 'без уровня'}» -> «{names.get(g.level_id, g.level_id)}»")
        total += n
        groups[g.id] = g
    changed = 0
    for g in groups.values():
        changed += await sync_lesson_levels(db, g)
    if commit:
        await db.commit()
    else:
        await db.rollback()
    lines.append(f"TOTAL: {len(groups)} groups, {total} lessons listed, {changed} lessons {'changed' if commit else 'would change (preview, nothing saved)'}")
    return "\n".join(lines)
