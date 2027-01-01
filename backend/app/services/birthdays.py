"""Birthday greetings (owner's ТЗ 26.12.2026).

Current students (active, frozen, waiting for a group) are greeted automatically in the platform's chats at 10:00: the
student and, under 18, each parent with an account. WhatsApp is never written by the programme: at 09:00 (Mon–Sat; a Sunday
birthday on Monday, «с прошедшим») the office manager of the branch (for leads: the lead's sales manager) gets one task
per person with a ready text for every recipient, a wa.me link and «Отправлено». Former students and leads who did not buy
get the gift: 10 % off the first month and a free trial, valid 14 days. One case per person and year: no doubles.
The school's own texts are kept in the settings (never in the code repository)."""
import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import extract, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (BirthdayCase, Lead, LeadStage, Payment, Role, Setting, Student, StudentGuardian, Task, TaskAssignee, User,
                        UserBranch, UserRole)
from app.models.learning import StudentStatus
from app.models.work import TaskStatus
from app.services.clock import at_local, local, now

KEY = "birthdays"
CURRENT = (StudentStatus.ACTIVE, StudentStatus.FROZEN, StudentStatus.WAITING)
FORMER = (StudentStatus.FINISHED, StudentStatus.LEFT)
KINDS = ("student", "parent", "gift_adult", "gift_parent")
SURNAME = re.compile(r"(ов|ова|ев|ева|ин|ина|ын|ына|ұлы|улы|қызы|кызы|ский|ская|енко|ко|ян|дзе|швили)$", re.I)
# Plain defaults: the owner puts the school's texts in «Поздравления» → «Настройки». {name}, {date} are filled in.
DEFAULT_TEXTS = {
    "student": {"ru": "{name}, с днём рождения! 🎂 One English желает здоровья, радости и новых успехов!",
                "kk": "{name}, туған күніңізбен! 🎉 One English сізге денсаулық, қуаныш және жаңа жетістіктер тілейді!"},
    "parent": {"ru": "Уважаемые родители! Сегодня день рождения: {name}. One English от души поздравляет вашу семью! 🎂",
               "kk": "Құрметті ата-ана! Бүгін {name} туған күнін атап өтуде. One English отбасыңызды құттықтайды! 🎉"},
    "gift_adult": {"ru": "{name}, с днём рождения! 🎂 Дарим скидку {pct}% на первый месяц и бесплатный пробный урок до {date}.",
                   "kk": "{name}, туған күніңізбен! 🎉 Алғашқы айға {pct}% жеңілдік пен тегін сынақ сабағы {date} дейін."},
    "gift_parent": {"ru": "Уважаемые родители! Сегодня день рождения: {name}. Дарим скидку {pct}% на первый месяц и бесплатный пробный урок до {date}.",
                    "kk": "Құрметті ата-ана! Бүгін {name} туған күні. Алғашқы айға {pct}% жеңілдік пен тегін сынақ сабағы {date} дейін."},
}
LATE = {"ru": (("с днём рождения", "с прошедшим днём рождения"), ("сегодня день рождения", "вчера был день рождения")),
        "kk": (("туған күніңізбен", "өткен туған күніңізбен"), ("бүгін", "кеше"))}
DEFAULT = {"enabled": False, "branch_ids": [], "chats_current": True, "task_current": True, "task_former": True, "task_lead": True,
           "chat_time": "10:00", "task_time": "09:00", "due_time": "12:00", "discount_pct": 10, "discount_days": 14, "texts": {}}


async def config(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    v = (row.value or {}).get("v") if row else None
    return {**DEFAULT, **(v if isinstance(v, dict) else {})}


async def save(db: AsyncSession, cfg: dict) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    if row is None:
        row = Setting(key=KEY, value={"v": {}})
        db.add(row)
    row.value = {"v": {k: cfg[k] for k in DEFAULT if k in cfg}}
    await db.flush()
    return await config(db)


def _hm(s: str | None, d: str) -> time:
    try:
        h, m = (s or d).split(":")
        return time(int(h), int(m))
    except ValueError:
        h, m = d.split(":")
        return time(int(h), int(m))


def first_name(full: str | None) -> str | None:
    """«Фамилия Имя» is the school's order; a word that looks like a surname is skipped either way."""
    words = [w for w in re.split(r"\s+", (full or "").strip()) if w and not w.endswith(".")]
    if not words:
        return None
    if len(words) == 1:
        return words[0] if not SURNAME.search(words[0]) else None
    if SURNAME.search(words[0]):
        return words[1]
    if SURNAME.search(words[1]):
        return words[0]
    return words[1]


def birthday_in(born: date, year: int) -> date:
    try:
        return born.replace(year=year)
    except ValueError:  # 29 February in a common year → 28 February
        return date(year, 2, 28)


def age_on(born: date | None, d: date) -> int | None:
    if not born:
        return None
    return d.year - born.year - ((d.month, d.day) < (born.month, born.day))


def text_for(cfg: dict, kind: str, lang: str, name: str, until: date | None, late: bool) -> str:
    texts = cfg.get("texts") or {}
    tpl = (texts.get(kind + "_late") or {}).get(lang) if late else None
    if not tpl:
        tpl = (texts.get(kind) or {}).get(lang) or DEFAULT_TEXTS[kind][lang]
        if late:
            for a, b in LATE[lang]:
                tpl = tpl.replace(a, b).replace(a[:1].upper() + a[1:], b[:1].upper() + b[1:])
    return (tpl.replace("{name}", name).replace("{date}", until.strftime("%d.%m.%Y") if until else "")
            .replace("{pct}", str(cfg.get("discount_pct") or 10)))


def _digits(p: str | None) -> str:
    return re.sub(r"\D", "", p or "")[-10:]


async def _people_on(db: AsyncSession, d: date) -> tuple[list[Student], list[Lead]]:
    days = [(d.month, d.day)] + ([(2, 29)] if (d.month, d.day) == (2, 28) and birthday_in(date(2000, 2, 29), d.year) == date(d.year, 2, 28) else [])
    cond = or_(*[(extract("month", Student.birth_date) == m) & (extract("day", Student.birth_date) == dd) for m, dd in days])
    students = list(await db.scalars(select(Student).where(Student.archived_at.is_(None), Student.birth_date.is_not(None), cond,
                                                           Student.status.in_(CURRENT + FORMER), Student.no_greet.is_(False))))
    lcond = or_(*[(extract("month", Lead.birth_date) == m) & (extract("day", Lead.birth_date) == dd) for m, dd in days])
    leads = list(await db.scalars(select(Lead).join(LeadStage, LeadStage.id == Lead.stage_id).where(
        Lead.archived_at.is_(None), Lead.birth_date.is_not(None), lcond, Lead.no_greet.is_(False), Lead.student_id.is_(None),
        LeadStage.is_won.is_(False))))
    return students, leads


async def _guardians(db: AsyncSession, student_id: int) -> list[User]:
    return list(await db.scalars(select(User).join(StudentGuardian, StudentGuardian.user_id == User.id)
                                 .where(StudentGuardian.student_id == student_id).order_by(StudentGuardian.id)))


async def _office(db: AsyncSession, branch_id: int | None) -> int | None:
    ids = list(await db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
                                .join(UserBranch, UserBranch.user_id == User.id)
                                .where(Role.code == "office_manager", UserBranch.branch_id == branch_id, User.is_active.is_(True),
                                       User.archived_at.is_(None), Role.archived_at.is_(None)).order_by(User.id)))
    if ids:
        return ids[0]
    from app.services.retention import branch_admins
    return (await branch_admins(db, branch_id) or [None])[0]


def _lang(u: User | None) -> str:
    return "kk" if u is not None and (u.locale or "").startswith("kk") else "ru"


async def recipients_for_student(db: AsyncSession, cfg: dict, s: Student, d: date, until: date | None, late: bool) -> list[dict]:
    name = first_name(s.full_name) or s.full_name
    adult = (age_on(s.birth_date, d) or 0) >= 18
    current = s.status in CURRENT
    out: list[dict] = []
    parents = [] if adult else await _guardians(db, s.id)
    seen = set()
    for g in parents:
        if not g.phone or _digits(g.phone) in seen:
            continue
        seen.add(_digits(g.phone))
        kind = "parent" if current else "gift_parent"
        out.append({"key": f"p{g.id}", "who": "parent", "name": g.full_name, "phone": g.phone, "kind": kind, "lang": _lang(g),
                    "texts": {lg: text_for(cfg, kind, lg, name, until, late) for lg in ("ru", "kk")}})
    student_user = await db.get(User, s.user_id) if s.user_id else None
    if s.phone and _digits(s.phone) not in seen and (adult or current):
        kind = "student" if current else "gift_adult"
        out.append({"key": "s", "who": "student", "name": s.full_name, "phone": s.phone, "kind": kind, "lang": _lang(student_user),
                    "texts": {lg: text_for(cfg, kind, lg, name, until, late) for lg in ("ru", "kk")}})
    return out


def recipients_for_lead(cfg: dict, x: Lead, until: date | None, late: bool) -> list[dict]:
    if x.child_name:
        name, kind, phone, who = first_name(x.child_name) or x.child_name, "gift_parent", x.parent_phone or x.phone, x.parent_name or x.full_name
    else:
        name, kind, phone, who = first_name(x.full_name) or x.full_name, "gift_adult", x.phone, x.full_name
    if not phone:
        return []
    return [{"key": "l", "who": "parent" if x.child_name else "lead", "name": who, "phone": phone, "kind": kind, "lang": "ru",
             "texts": {lg: text_for(cfg, kind, lg, name, until, late) for lg in ("ru", "kk")}}]


async def _paid(db: AsyncSession, lead: Lead) -> bool:
    return bool(lead.student_id and await db.scalar(select(Payment.id).where(Payment.student_id == lead.student_id).limit(1)))


def _allowed(cfg: dict, branch_id: int | None) -> bool:
    return not cfg.get("branch_ids") or branch_id in cfg["branch_ids"]


async def _case(db: AsyncSession, kind: str, ref: int, year: int) -> BirthdayCase | None:
    return await db.scalar(select(BirthdayCase).where(BirthdayCase.kind == kind, BirthdayCase.ref_id == ref, BirthdayCase.year == year))


async def chats(db: AsyncSession, cfg: dict, d: date, t: datetime) -> int:
    """The platform's chats: current students and their parents (under 18), with a push. One per chat per year."""
    from app.services.chats import school_notice
    from app.services.messaging import notify_user

    students, _ = await _people_on(db, d)
    sent = 0
    for s in students:
        if s.status not in CURRENT or not _allowed(cfg, s.branch_id):
            continue
        case = await _case(db, "student", s.id, d.year)
        if case is None:
            case = BirthdayCase(kind="student", ref_id=s.id, year=d.year, day=d, group="current", branch_id=s.branch_id, name=s.full_name,
                                recipients=[], chats=[], status="open")
            db.add(case)
            await db.flush()
        done = {c["user_id"] for c in case.chats or [] if c.get("status") == "sent"}
        name = first_name(s.full_name)
        log = list(case.chats or [])
        if not name:
            log.append({"user_id": None, "who": "student", "status": "skipped", "why": "имя не определено", "at": t.isoformat()})
            case.chats = log
            continue
        targets: list[tuple[User, str]] = []
        if s.user_id:
            u = await db.get(User, s.user_id)
            if u is not None:
                targets.append((u, "student"))
        if (age_on(s.birth_date, d) or 0) < 18:
            targets += [(g, "parent") for g in await _guardians(db, s.id)]
        for u, who in targets:
            if u.id in done:
                continue
            text = text_for(cfg, who, _lang(u), name, None, False)
            try:
                await school_notice(db, u.id, text, s.branch_id)
                await notify_user(db, u.id, "birthday", text[:120])
                log.append({"user_id": u.id, "who": who, "status": "sent", "at": t.isoformat()})
                sent += 1
            except Exception as e:  # noqa: BLE001  the WhatsApp task is made anyway
                log.append({"user_id": u.id, "who": who, "status": "error", "why": type(e).__name__, "at": t.isoformat()})
        case.chats = log
    return sent


async def _make_task(db: AsyncSession, cfg: dict, case: BirthdayCase, who: int, t: datetime, extra_note: str | None = None) -> Task:
    due = at_local(local(t).date(), _hm(cfg.get("due_time"), "12:00"))
    title = ("Найти номер и поздравить: " if not case.recipients else
             "Поздравить с прошедшим днём рождения: " if case.late else "Поздравить с днём рождения: ") + case.name
    task = Task(title=title[:255], description=extra_note, creator_id=who, branch_id=case.branch_id, due_at=max(due, t + timedelta(minutes=30)),
                status=TaskStatus.NEW, link_type="birthday", link_id=case.id, auto_kind="birthday")
    db.add(task)
    await db.flush()
    db.add(TaskAssignee(task_id=task.id, user_id=who))
    case.task_id, case.assignee_id = task.id, who
    return task


async def tasks(db: AsyncSession, cfg: dict, d: date, t: datetime) -> int:
    """09:00 Mon–Sat: one WhatsApp task per person. On Monday also yesterday's (Sunday) birthdays, «с прошедшим»."""
    if local(t).weekday() == 6:
        return 0
    made = 0
    days = [(d, False)] + ([(d - timedelta(days=1), True)] if local(t).weekday() == 0 else [])
    until_days = int(cfg.get("discount_days") or 14)
    for day, late in days:
        students, leads = await _people_on(db, day)
        phones = set()
        for s in students:
            group = "current" if s.status in CURRENT else "former"
            if not cfg.get(f"task_{group}") or not _allowed(cfg, s.branch_id):
                continue
            phones |= {_digits(s.phone)} if s.phone else set()
            phones |= {_digits(g.phone) for g in await _guardians(db, s.id) if g.phone}
            case = await _case(db, "student", s.id, day.year)
            if case is not None and case.task_id:
                continue
            until = day + timedelta(days=until_days) if group == "former" else None
            rec = await recipients_for_student(db, cfg, s, day, until, late)
            if case is None:
                case = BirthdayCase(kind="student", ref_id=s.id, year=day.year, day=day, group=group, branch_id=s.branch_id, name=s.full_name,
                                    recipients=[], chats=[], status="open")
                db.add(case)
                await db.flush()
            case.group, case.late, case.recipients = group, late, rec
            if not first_name(s.full_name):
                note = "Имя в карточке не определено: исправьте ФИО ученика."
            else:
                note = None
            who = await _office(db, s.branch_id)
            if who:
                await _make_task(db, cfg, case, who, t, note)
                made += 1
        for x in leads:
            if not cfg.get("task_lead") or not _allowed(cfg, x.branch_id) or await _paid(db, x):
                continue
            if {_digits(x.phone), _digits(x.parent_phone)} & (phones - {""}):
                continue  # the same person is greeted as a student
            case = await _case(db, "lead", x.id, day.year)
            if case is not None and case.task_id:
                continue
            until = day + timedelta(days=until_days)
            if case is None:
                case = BirthdayCase(kind="lead", ref_id=x.id, year=day.year, day=day, group="lead", branch_id=x.branch_id,
                                    name=x.child_name or x.full_name, recipients=[], chats=[], status="open")
                db.add(case)
                await db.flush()
            case.late, case.recipients = late, recipients_for_lead(cfg, x, until, late)
            who = x.assignee_id or await _office(db, x.branch_id)
            if who:
                await _make_task(db, cfg, case, who, t)
                made += 1
    return made


async def remind(db: AsyncSession, t: datetime) -> int:
    """12:00: the manager is reminded of an open task; 18:00: the director sees the ones still open."""
    from app.services.messaging import notify_user
    from app.services.retention import branch_admins

    n = 0
    lt = local(t)
    for case in await db.scalars(select(BirthdayCase).where(BirthdayCase.status == "open", BirthdayCase.task_id.is_not(None),
                                                            BirthdayCase.day >= lt.date() - timedelta(days=2))):
        task = await db.get(Task, case.task_id)
        if task is None or task.status in (TaskStatus.DONE, TaskStatus.CANCELLED):
            continue
        if case.reminded < 1 and lt.time() >= time(12, 0) and case.assignee_id:
            await notify_user(db, case.assignee_id, "task", f"Не забудьте поздравить: {case.name}", link=f"/birthdays?case={case.id}")
            case.reminded, n = 1, n + 1
        if case.reminded < 2 and lt.time() >= time(18, 0):
            for uid in await branch_admins(db, case.branch_id):
                await notify_user(db, uid, "task", f"Не поздравили: {case.name}", link=f"/birthdays?case={case.id}")
            case.reminded, n = 2, n + 1
    return n


async def tick(db: AsyncSession, t: datetime | None = None) -> dict:
    t = t or now()
    cfg = await config(db)
    if not cfg.get("enabled"):
        return {"skipped": "off"}
    lt = local(t)
    d = lt.date()
    out = {}
    if cfg.get("chats_current") and _hm(cfg.get("chat_time"), "10:00") <= lt.time() < time(20, 0):
        out["chats"] = await chats(db, cfg, d, t)
    if lt.time() >= _hm(cfg.get("task_time"), "09:00"):
        out["tasks"] = await tasks(db, cfg, d, t)
    out["reminded"] = await remind(db, t)
    return out


async def mark(db: AsyncSession, case: BirthdayCase, key: str, sent: bool, fail: str | None, actor_id: int, t: datetime) -> BirthdayCase:
    """«Отправлено» or «Не отправлено» with a reason for one recipient; all marked → the task closes. The gift starts."""
    rec = [dict(r) for r in case.recipients or []]
    hit = next((r for r in rec if r["key"] == key), None)
    if hit is None:
        raise ValueError("Получатель не найден")
    hit.update({"sent_at": t.isoformat() if sent else None, "fail": None if sent else (fail or "другое"), "by": actor_id})
    case.recipients = rec
    if sent and case.group in ("former", "lead") and not case.discount_until:
        cfg = await config(db)
        case.discount_until = (case.day or local(t).date()) + timedelta(days=int(cfg.get("discount_days") or 14))
    if all(r.get("sent_at") or r.get("fail") for r in rec):
        case.status = "done"
        task = await db.get(Task, case.task_id) if case.task_id else None
        if task is not None and task.status not in (TaskStatus.DONE, TaskStatus.CANCELLED):
            task.status, task.done_at = TaskStatus.DONE, t
    return case


async def discount(db: AsyncSession, kind: str, ref_id: int, today_: date) -> date | None:
    return await db.scalar(select(BirthdayCase.discount_until).where(
        BirthdayCase.kind == kind, BirthdayCase.ref_id == ref_id, BirthdayCase.discount_until >= today_).order_by(BirthdayCase.discount_until.desc()).limit(1))
