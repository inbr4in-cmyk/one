"""Cabinet accounts for students whose cards were made without one (owner, 10.12.2026)."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Student, User
from app.models.identity import UserKind


async def grant(db: AsyncSession, commit: bool) -> str:
    from app.modules.students.router import ensure_role  # the same account the student card makes

    rows = (await db.scalars(select(Student).where(
        Student.user_id.is_(None), Student.archived_at.is_(None), Student.phone.is_not(None), Student.phone != "",
        Student.status.in_(("active", "frozen", "waiting"))).order_by(Student.id))).all()
    twice = set((await db.scalars(select(Student.phone).where(Student.archived_at.is_(None), Student.phone.is_not(None))
                                  .group_by(Student.phone).having(func.count() > 1))).all())
    done, skipped = 0, []
    for s in rows:
        if s.phone in twice:
            skipped.append(f"{s.id} {s.full_name}: телефон у двух учеников")
            continue
        u = await db.scalar(select(User).where(User.phone == s.phone))
        if u is not None and u.kind != UserKind.STUDENT:
            skipped.append(f"{s.id} {s.full_name}: телефон занят ({'сотрудник' if u.kind == UserKind.STAFF else 'родитель'})")
            continue
        if u is not None and await db.scalar(select(Student.id).where(Student.user_id == u.id)):
            skipped.append(f"{s.id} {s.full_name}: телефон занят другим учеником")
            continue
        if commit:
            if u is None:
                u = User(kind=UserKind.STUDENT, full_name=s.full_name, phone=s.phone, locale="ru")
                db.add(u)
                await db.flush()
            await ensure_role(db, u, UserKind.STUDENT)
            s.user_id = u.id
        done += 1
    if commit:
        await db.commit()
    return "\n".join([f"{'given' if commit else 'to give'}: {done}, skipped: {len(skipped)}", *skipped])
