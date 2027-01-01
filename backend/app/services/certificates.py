"""Certificates of level completion (owner's ТЗ, 17.12.2026): issued by themselves when a Final Test is fully checked
(status done) with at least 60 % of the points; one per student and level; the printed values are kept in the row."""
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import get_settings
from app.models import Attempt, Branch, Certificate, Group, Level, OldTestScore, Student, Test, TestSession, User
from app.services.clock import local, now, today

PASS_PERCENT = 60  # owner 28.11 / 17.12: from 60 % the Final Test is passed
BRANCH_EN = {"север": "Sever", "янги шахар": "Yangi Shahar"}

_TR = {"а": "a", "ә": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z",
       "и": "i", "й": "y", "і": "i", "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "ң": "ng", "о": "o", "ө": "o",
       "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ұ": "u", "ү": "u", "ф": "f", "х": "kh", "һ": "h", "ц": "ts",
       "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}


def latin(full_name: str) -> str:
    """«Фамилия Имя Отчество» → «Imya Familiya» in Latin letters, without the patronymic."""
    parts = [p for p in (full_name or "").replace("\u00a0", " ").split() if p]
    if len(parts) >= 2:
        parts = [parts[1], parts[0]]

    def tr(word: str) -> str:
        out = "".join(_TR.get(ch.lower(), ch.lower()) if ch.lower() in _TR else ch for ch in word)
        return "-".join(x[:1].upper() + x[1:].lower() for x in out.split("-"))
    return " ".join(tr(p) for p in parts)


async def name_en(db: AsyncSession, obj: Student | User) -> str:
    """The Latin name of a student or a staff member; an empty field is filled from the Cyrillic one (an edited one stays)."""
    if not obj.name_en:
        obj.name_en = latin(obj.full_name)[:255] or None
        await db.flush()
    return obj.name_en or obj.full_name


def site() -> str:
    return get_settings().site_url.rstrip("/")


def verify_url(token: str) -> str:
    return f"{site()}/cert/{token}"


def qr_svg(url: str) -> str:
    """The QR of the check page as an SVG data URI, to show it on the student's road (owner, 18.12.2026)."""
    import segno
    return segno.make(url, error="m").svg_data_uri(scale=4, border=1, dark="#0b2a6d")


def percent_ok(score: int | None, max_score: int | None) -> bool:
    return bool(max_score) and score is not None and score * 100 >= PASS_PERCENT * max_score


async def _group(db: AsyncSession, a: Attempt, t: Test) -> Group | None:
    """The group the test was taken in (its session); else the student's group of the test's level."""
    if a.session_id:
        g = await db.scalar(select(Group).join(TestSession, TestSession.group_id == Group.id).where(TestSession.id == a.session_id))
        if g:
            return g
    from app.modules.assessment.router import _group_on
    return await _group_on(db, a.student_id, t.level_id, local(a.finished_at or now()).date()) if t.level_id else None


async def _admins_notice(db: AsyncSession, branch_id: int | None, title: str, body: str) -> None:
    from app.services.messaging import notify_user
    from app.services.retention import branch_admins
    for uid in await branch_admins(db, branch_id):
        await notify_user(db, uid, "task", title, body=body[:255])


async def _scores(a: Attempt, t: Test) -> dict:
    return {"auto_score": int(a.auto_score or 0), "manual_score": int(a.manual_score or 0), "score": int(a.score or 0),
            "max_score": int(t.max_score or 100), "pass_mark": round(PASS_PERCENT * int(t.max_score or 100) / 100),
            "test_date": local(a.finished_at or now()).strftime("%d.%m.%Y")}


async def on_final_done(db: AsyncSession, a: Attempt, t: Test, actor_id: int | None = None) -> Certificate | None:
    """Called whenever a Final Test attempt is (re)checked. Issues, updates the score, or revokes."""
    if t.kind != "final" or not a.student_id:
        return None
    s = await db.get(Student, a.student_id)
    mine = await db.scalar(select(Certificate).where(Certificate.attempt_id == a.id, Certificate.revoked_at.is_(None)))
    good = a.status == "done" and a.voided_at is None and percent_ok(a.score, t.max_score)
    if mine is not None:
        if good:  # the teacher changed a mark, it is still a pass: new scores, same date of issue
            mine.data = {**mine.data, **(await _scores(a, t))}
        else:
            await revoke(db, mine, "Балл ниже проходного после проверки" if a.voided_at is None else "Попытка аннулирована", actor_id)
            from app.services.messaging import notify_user
            from app.services.retention import methodists
            for uid in await methodists(db, mine.branch_id):
                await notify_user(db, uid, "test", "Сертификат отозван", body=f"{s.full_name}: {mine.data.get('level_name')}",
                                  link=f"/students/{s.id}")
        return mine
    if not good or s is None:
        return None
    level = await db.get(Level, t.level_id) if t.level_id else None  # the test's level: the group may have moved up since
    if level is None:
        return None
    return await _issue(db, s, level, await _group(db, a, t), await _scores(a, t), actor_id, attempt_id=a.id)


async def _issue(db: AsyncSession, s: Student, level: Level, g: Group | None, scores: dict, actor_id: int | None,
                 attempt_id: int | None = None, old_score_id: int | None = None) -> Certificate | None:
    """One certificate per student and level (the first stays). Owner 18.12.2026: every good final gets one, also when
    the group of that day or its teacher is not known (that line is left empty on the certificate)."""
    if await db.scalar(select(Certificate.id).where(Certificate.student_id == s.id, Certificate.level_id == level.id,
                                                    Certificate.revoked_at.is_(None))):
        return None
    teacher = await db.get(User, g.teacher_id) if g is not None and g.teacher_id else None
    nxt = await db.get(Level, level.next_level_id) if level.next_level_id else None
    branch = await db.get(Branch, g.branch_id if g is not None else s.branch_id)
    data = {"student_name": await name_en(db, s), "level_name": level.name, "level_code": level.cert_code or "",
            **scores, "next_level": nxt.name if nxt else None,
            "teacher_name": await name_en(db, teacher) if teacher else "", "issue_date": today().strftime("%d.%m.%Y"),
            "branch_name": BRANCH_EN.get((branch.name if branch else "").strip().lower(), latin(branch.name) if branch else "")}
    c = Certificate(student_id=s.id, level_id=level.id, attempt_id=attempt_id, old_score_id=old_score_id,
                    group_id=g.id if g is not None else None, branch_id=branch.id if branch else None,
                    token=secrets.token_urlsafe(12), data=data, issued_at=now())
    db.add(c)
    await db.flush()
    await write_audit(db, actor_id=actor_id, action="certificate.issue", entity="student", entity_id=s.id, branch_id=c.branch_id,
                      after={"certificate": c.id, "level": level.name, "score": data["score"]})
    return c


async def on_old_final(db: AsyncSession, x: OldTestScore, actor_id: int | None = None) -> Certificate | None:
    """A Final Test result typed in by hand («Добавить старый результат»): the same 60 % rule; removing it revokes."""
    if x.kind != "final":
        return None
    mine = await db.scalar(select(Certificate).where(Certificate.old_score_id == x.id, Certificate.revoked_at.is_(None)))
    good = x.archived_at is None and percent_ok(x.score, x.max_score)
    if mine is not None:
        if not good:
            await revoke(db, mine, "Результат теста удалён", actor_id)
        return mine
    s = await db.get(Student, x.student_id)
    level = await db.get(Level, x.level_id)
    if not good or s is None or level is None:
        return None
    from app.modules.assessment.router import _group_on
    g = await _group_on(db, s.id, level.id, x.taken_on)
    scores = {"auto_score": 0, "manual_score": int(x.score), "score": int(x.score), "max_score": int(x.max_score),
              "pass_mark": round(PASS_PERCENT * int(x.max_score) / 100), "test_date": x.taken_on.strftime("%d.%m.%Y")}
    return await _issue(db, s, level, g, scores, actor_id, old_score_id=x.id)


async def revoke(db: AsyncSession, c: Certificate, reason: str, actor_id: int | None) -> None:
    c.revoked_at, c.revoke_reason, c.revoked_by = now(), reason[:255], actor_id
    await write_audit(db, actor_id=actor_id, action="certificate.revoke", entity="student", entity_id=c.student_id,
                      branch_id=c.branch_id, after={"certificate": c.id, "reason": reason})


def file_name(c: Certificate) -> str:
    import re
    base = f"Certificate_{c.data.get('student_name', '')}_{c.data.get('level_name', '')}"
    return re.sub(r"[^A-Za-z0-9_.+-]+", "_", base).strip("_")[:120] + ".pdf"


async def backfill(db: AsyncSession, commit: bool) -> None:
    """Job certificates-preview|fix: every good Final Test without a certificate yet, online attempts and the results
    typed in by hand (owner 18.12.2026: each student who passed well has his own certificate)."""
    made = []
    had = set(await db.scalars(select(Certificate.attempt_id).where(Certificate.attempt_id.is_not(None))))
    had_old = set(await db.scalars(select(Certificate.old_score_id).where(Certificate.old_score_id.is_not(None))))
    for a, t in (await db.execute(select(Attempt, Test).join(Test, Test.id == Attempt.test_id)
                                  .where(Test.kind == "final", Attempt.status == "done", Attempt.student_id.is_not(None),
                                         Attempt.voided_at.is_(None)).order_by(Attempt.finished_at))).all():
        if a.id in had:
            continue
        c = await on_final_done(db, a, t)
        if c is not None and c.attempt_id == a.id:
            made.append(c)
    for x in await db.scalars(select(OldTestScore).where(OldTestScore.kind == "final", OldTestScore.archived_at.is_(None))
                              .order_by(OldTestScore.taken_on, OldTestScore.id)):
        if x.id in had_old:
            continue
        c = await on_old_final(db, x)
        if c is not None and c.old_score_id == x.id:
            made.append(c)
    for c in made:
        src = "online" if c.attempt_id else "typed"
        print(f"{c.data['test_date']}  {c.data['student_name']}  {c.data['level_name']}  {c.data['score']}/{c.data['max_score']}  "
              f"{c.data['teacher_name'] or '-'}  {src}")
    print(f"{len(made)} certificates", "SAVED" if commit else "(preview, nothing saved)")
    await (db.commit() if commit else db.rollback())
