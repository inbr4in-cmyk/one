"""Teacher's bonus for a group kept full through the month (owner, 01.12.2026).

Counted on the 1st for the month before: the group had 12 or more students on the first day and no fewer on the last
→ 1000 for every held lesson; 10 or 11 and no fewer at the end → 500. The bonus is the group's teacher's, a separate
line of the salary; administrators get a notification."""
from calendar import monthrange
from datetime import date, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Accrual, Group, GroupMember, Lesson, User
from app.models.learning import LessonStatus
from app.services.clock import at_local, today
from app.services.payroll import accrue_once, period_locked

KIND = "group_keep"
TIERS = ((12, 1000), (10, 500))  # students on the first day → bonus per held lesson
AUTO_FROM = "2026-12"  # November 2026 is counted by hand after the owner saw it; later months on the 1st by themselves


def prev_period(d: date | None = None) -> str:
    last = (d or today()).replace(day=1) - timedelta(days=1)
    return f"{last.year:04d}-{last.month:02d}"


async def _members(db: AsyncSession, group_id: int, on: date) -> int:
    return await db.scalar(select(func.count(func.distinct(GroupMember.student_id))).where(
        GroupMember.group_id == group_id, GroupMember.joined_on <= on,
        or_(GroupMember.left_on.is_(None), GroupMember.left_on > on))) or 0


async def count(db: AsyncSession, period: str) -> list[dict]:
    y, m = int(period[:4]), int(period[5:7])
    first, last = date(y, m, 1), date(y, m, monthrange(y, m)[1])
    start, end = at_local(first, time(0)), at_local(last + timedelta(days=1), time(0))
    held = dict((await db.execute(
        select(Lesson.group_id, func.count()).where(
            Lesson.group_id.is_not(None), Lesson.starts_at >= start, Lesson.starts_at < end, Lesson.status != LessonStatus.CANCELLED,
            Lesson.attendance_marked_at.is_not(None), Lesson.is_support.is_(False), Lesson.is_trial.is_(False)).group_by(Lesson.group_id))).all())
    out = []
    for g in await db.scalars(select(Group).where(Group.id.in_(held or {0}), Group.kind == "group", Group.teacher_id.is_not(None)).order_by(Group.name)):
        was, now_ = await _members(db, g.id, first), await _members(db, g.id, last)
        per = next((sum_ for n, sum_ in TIERS if was >= n), 0)
        if per and now_ >= was:
            out.append({"group_id": g.id, "group": g.name, "branch_id": g.branch_id, "teacher_id": g.teacher_id, "was": was, "now": now_,
                        "lessons": held[g.id], "per_lesson": per, "amount": per * held[g.id]})
    return out


async def run(db: AsyncSession, period: str, commit: bool) -> dict:
    from app.services.crm import alert
    from app.services.retention import branch_admins

    rows = await count(db, period)
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r["teacher_id"] for r in rows} or {0})))).all())
    y, m = int(period[:4]), int(period[5:7])
    out = {"period": period, "groups": len(rows), "total": 0, "new": 0, "by_teacher": {}, "lines": [], "skipped": [], "applied": commit}
    per_branch: dict[int, int] = {}
    for r in rows:
        who = names.get(r["teacher_id"])
        line = f"{r['group']} ({who}): {r['was']} -> {r['now']} уч., {r['lessons']} ур. x {r['per_lesson']} = {r['amount']}"
        if await period_locked(db, period, r["branch_id"]):
            out["skipped"].append(line + " (зарплата за месяц утверждена)")
            continue
        made = await accrue_once(
            db, user_id=r["teacher_id"], kind=KIND, amount=r["amount"], ref=(f"group:{period}", r["group_id"]), on=date(y, m, 1),
            branch_id=r["branch_id"],
            description=f"Бонус за сохранение группы {r['group']}: {r['was']} уч. в начале, {r['now']} в конце, {r['lessons']} ур. × {r['per_lesson']}")
        if not made and not await db.scalar(select(Accrual.id).where(Accrual.kind == KIND, Accrual.ref_type == f"group:{period}", Accrual.ref_id == r["group_id"])):
            out["skipped"].append(line + " (учитель на окладе)")
            continue
        out["total"] += r["amount"]
        out["by_teacher"][who] = out["by_teacher"].get(who, 0) + r["amount"]
        out["lines"].append(line)
        if made:
            out["new"] += 1
            per_branch[r["branch_id"]] = per_branch.get(r["branch_id"], 0) + r["amount"]
    if commit:
        for branch_id, total in per_branch.items():
            for uid in await branch_admins(db, branch_id):
                await alert(db, uid, "payroll", f"Бонусы за сохранение групп за {m:02d}.{y}: {total} ₸", link="/payroll")
        await db.commit()
    else:
        await db.rollback()
    return out


async def monthly(db: AsyncSession) -> dict | None:
    """Nightly: on the 1st, the bonus of the month that has just ended."""
    period = prev_period()
    if today().day != 1 or period < AUTO_FROM:
        return None
    return await run(db, period, True)
