"""Cabinet accounts for students whose cards were made without one (owner, 10.12.2026)."""
import re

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


CHILD_AGE = 14
# The old CRM import left the parent's number in the notes: «Контакт: мама +77011234567».
NOTE_CONTACT = re.compile(r"Контакт:\s*(мама|папа|родитель)\s*:?\s*(\+?[78][\d\s()-]{9,16}\d)", re.IGNORECASE)
RELATION = {"мама": "Мама", "папа": "Папа", "родитель": None}


async def parent_phones(db: AsyncSession, commit: bool) -> str:
    """`python -m app.jobs parent-phones-preview|fix` (owner, 21.12.2026): children whose «Родители» block is empty.
    1) The old CRM note «Контакт: мама +7…» becomes the parent (if it is the child's «Телефон» too, that field is emptied).
    2) Otherwise the child's «Телефон» is the parent's when the same number is on two or more children (brothers and
    sisters) or the child is younger than 14: it moves to «Родители» and the child's field is emptied.
    The family cabinet of the number then shows every child of it. Older students and cards without a birth date stay."""
    from app.core.audit import write_audit
    from app.core.security import normalize_phone
    from app.models import StudentGuardian
    from app.modules.students.router import add_guardian
    from app.modules.students.schemas import GuardianIn
    from app.services.clock import today

    rows = (await db.scalars(select(Student).where(
        Student.archived_at.is_(None), Student.status.in_(("active", "frozen", "waiting")),
        ~Student.id.in_(select(StudentGuardian.student_id))).order_by(Student.id))).all()
    twice = set((await db.scalars(select(Student.phone).where(Student.archived_at.is_(None), Student.phone.is_not(None))
                                  .group_by(Student.phone).having(func.count() > 1))).all())
    t = today()
    counts = {"notes": 0, "field": 0, "kept": 0, "skipped": 0}
    lines = []
    for s in rows:
        m = NOTE_CONTACT.search(s.notes or "")
        phone, relation, why = None, None, None
        if m and len(normalize_phone(m.group(2))) == 12:
            phone, relation, why = normalize_phone(m.group(2)), RELATION[m.group(1).lower()], "из заметки старой CRM"
        elif s.phone:
            age = (t.year - s.birth_date.year - ((t.month, t.day) < (s.birth_date.month, s.birth_date.day))) if s.birth_date else None
            if s.phone in twice:
                phone, why = s.phone, "номер у нескольких детей"
            elif age is not None and age < CHILD_AGE:
                phone, why = s.phone, f"ребёнку {age} лет"
        if phone is None:
            counts["kept"] += 1
            continue
        if await db.scalar(select(User.id).where(User.phone == phone, User.kind == UserKind.STAFF)):
            counts["skipped"] += 1
            lines.append(f"  пропущен {s.id} {s.full_name}: номер сотрудника")
            continue
        clear = s.phone == phone
        counts["notes" if why.startswith("из заметки") else "field"] += 1
        lines.append(f"  {s.id} {s.full_name}: {phone[:-4]}**** → {relation or 'родитель'} ({why}"
                     + ("; телефон ученика очищается" if clear else "") + ")")
        if commit:
            await add_guardian(db, s, GuardianIn(full_name=relation and f"{relation} {s.full_name.split()[0]}"
                                                 or f"Родитель {s.full_name.split()[0]}", phone=phone, relation=relation))
            if clear:
                s.phone = None
            await write_audit(db, actor_id=None, action="student.parent_phone", entity="student", entity_id=s.id,
                              branch_id=s.branch_id, note=f"Родитель: {why}")
            await db.flush()
    if commit:
        await db.commit()
    head = (f"{'добавлено' if commit else 'добавить'} родителей: из заметок {counts['notes']}, из телефона ученика {counts['field']}; "
            f"пропущено {counts['skipped']}; не тронуты (нет заметки, старше {CHILD_AGE} или без даты рождения): {counts['kept']}")
    print(head)
    print("\n".join(lines))
    return head
