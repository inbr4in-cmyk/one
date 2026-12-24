"""«Найм» (owner's ТЗ 24.12.2026): the hiring funnel's rules — stages, settings, history, duplicates, tasks, reminders,
the «Принять» step and the HR documents (order of hire, labour contract) filled from the school's own Word templates.

Legal texts are never written here: the school uploads its templates; the programme only puts the values in."""
import os
import re
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import normalize_phone
from app.models import Role, Setting, Student, Task, TaskAssignee, User
from app.models.hiring import Candidate, CandidateEvent, HireStage, HrDocument, Interview, InterviewScore, Vacancy
from app.models.org import Branch
from app.models.work import TaskStatus
from app.services.clock import local, now, today
from app.services.messaging import notify_user

STAGES = [
    ("new", "Новый отклик", 24, "work", False), ("screen", "Отбор резюме", 24, "work", False),
    ("interview_set", "Собеседование назначено", None, "work", False), ("interview_done", "Собеседование проведено", 24, "work", False),
    ("demo", "Пробный урок и тест", 72, "work", True), ("decision", "Решение", 48, "work", False),
    ("intern", "Стажировка", None, "work", False), ("hired", "Принят", None, "won", False),
    ("rejected", "Отказ", None, "lost", False), ("reserve", "Кадровый резерв", None, "reserve", False),
]
SOURCES = ("hh", "whatsapp", "instagram", "site", "referral", "walk_in", "other", "self")
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)
CFG = "hiring"

_C = lambda name, w=1: {"name": name, "weight": w}  # noqa: E731
DEFAULT_CFG: dict = {
    "reject_reasons": [
        "Не подходит опыт", "Низкий уровень английского", "Не прошёл пробный урок", "Не устроила зарплата",
        "Не устроил график", "Не пришёл на собеседование", "Не выходит на связь", "Кандидат отказался сам",
        "Взяли другого кандидата", "Другое",
    ],
    # score sheets: 1–5 per criterion with a weight; picked by the vacancy (or by the role of the vacancy)
    "forms": {
        "teacher": {"name": "Учитель: собеседование", "criteria": [
            _C("Разговорный английский", 2), _C("Грамматика", 2), _C("Методика"), _C("Работа с детьми"),
            _C("Общение с родителями"), _C("Мотивация")]},
        "teacher_demo": {"name": "Учитель: пробный урок", "criteria": [
            _C("Структура урока"), _C("Вовлечение учеников", 2), _C("Английский на уроке", 2), _C("Тайминг"),
            _C("Обратная связь")]},
        "office": {"name": "Продажи и офис", "criteria": [
            _C("Ролевая игра «звонок клиенту»", 2), _C("Работа с CRM"), _C("Грамотность письма"), _C("Стрессоустойчивость")]},
        "other": {"name": "Другие должности", "criteria": [
            _C("Опыт"), _C("Портфолио"), _C("График"), _C("Надёжность")]},
    },
    # texts the staff copy or open in WhatsApp themselves (the school never writes first by itself)
    "messages": {
        "invite_ru": "Здравствуйте, {name}! Это One English. Приглашаем вас на собеседование {when}, {place}. Подтвердите, пожалуйста.",
        "invite_kk": "Сәлеметсіз бе, {name}! Бұл One English. Сізді {when} сұхбатқа шақырамыз, {place}. Растаңызшы.",
        "reject_ru": "Здравствуйте, {name}! Спасибо за интерес к One English и время на собеседование. Сейчас мы выбрали другого кандидата. Желаем удачи!",
        "reject_kk": "Сәлеметсіз бе, {name}! One English-ке қызығушылық танытып, уақыт бөлгеніңізге рақмет. Қазір басқа үміткерді таңдадық. Сәттілік тілейміз!",
        "offer_ru": "Здравствуйте, {name}! Рады пригласить вас в One English на должность «{position}», {branch}. Выход {start}.",
        "offer_kk": "Сәлеметсіз бе, {name}! Сізді One English-ке «{position}» қызметіне шақырамыз, {branch}. Жұмысқа шығу {start}.",
    },
    # the data asked only at «Приём» (kept sealed); the list is the school's
    "hire_fields": ["Удостоверение личности (номер, кем и когда выдано)", "ИИН", "Адрес проживания"],
    "numbering": {"hire_order": "{n}-к", "labour_contract": "ТД-{n}/{yy}"},
    "retention_days": 365,  # a rejected candidate's personal data are removed after this many days (0 = keep)
    "hire_by_branch_admin": False,  # the owner lets branch admins press «Принять» and make the HR documents
}
DOC_KINDS = {"hire_order": "Приказ о приёме на работу", "labour_contract": "Трудовой договор"}
DOC_FIELDS = {
    "doc_no", "doc_date", "doc_date_text", "employee_name", "employee_document", "employee_iin", "employee_address",
    "employee_phone", "employee_birth_date", "position", "branch_name", "branch_address", "hire_date", "hire_date_text",
    "pay_text", "salary", "probation", "order_no", "order_date", "contract_no", "contract_date", "employer_name", "director",
}
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")


# ---------- settings ----------
async def config(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == CFG))
    v = (row.value or {}).get("v") if row else None
    v = v if isinstance(v, dict) else {}
    out = {k: v.get(k, d) for k, d in DEFAULT_CFG.items()}
    out["messages"] = {**DEFAULT_CFG["messages"], **(v.get("messages") or {})}
    out["numbering"] = {**DEFAULT_CFG["numbering"], **(v.get("numbering") or {})}
    return out


async def save_config(db: AsyncSession, value: dict, actor_id: int) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == CFG))
    if row is None:
        row = Setting(key=CFG, value={})
        db.add(row)
    cur = await config(db)
    cur.update({k: v for k, v in value.items() if k in DEFAULT_CFG and v is not None})
    row.value, row.updated_by = {"v": cur}, actor_id
    await db.flush()
    return cur


async def ensure_stages(db: AsyncSession) -> None:
    have = set(await db.scalars(select(HireStage.code)))
    for i, (code, name, hang, kind, teacher) in enumerate(STAGES):
        if code not in have:
            db.add(HireStage(code=code, name=name, sort=i, hang_hours=hang, kind=kind, teacher_only=teacher))
    await db.flush()


async def stage(db: AsyncSession, code: str) -> HireStage:
    s = await db.scalar(select(HireStage).where(HireStage.code == code))
    if s is None:
        await ensure_stages(db)
        s = await db.scalar(select(HireStage).where(HireStage.code == code))
    return s


# ---------- time: «рабочие часы» are Mon–Sat ----------
def add_work_hours(start: datetime, hours: int) -> datetime:
    t, left = start, hours
    while left > 0:
        t += timedelta(hours=1)
        if local(t).weekday() != 6:
            left -= 1
    return t


# ---------- history, duplicates ----------
async def event(db: AsyncSession, c: Candidate, kind: str, text: str | None = None, actor_id: int | None = None,
                meta: dict | None = None) -> None:
    db.add(CandidateEvent(candidate_id=c.id, at=now(), kind=kind, text=(text or "")[:4000] or None, actor_id=actor_id, meta=meta or {}))


def phone_or_none(v: str | None) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    p = normalize_phone(v)
    return p if len(p) >= 8 else None


async def duplicates(db: AsyncSession, phone: str | None, email: str | None, exclude: int | None = None) -> list[dict]:
    """The same phone or e-mail among candidates, staff (archived too) and students (ТЗ 5.3)."""
    out: list[dict] = []
    email = (email or "").strip().lower() or None
    if not phone and not email:
        return out
    cond = [c for c in ((Candidate.phone == phone) if phone else None, (func.lower(Candidate.email) == email) if email else None) if c is not None]
    q = select(Candidate).where(or_(*cond))
    if exclude:
        q = q.where(Candidate.id != exclude)
    for c in await db.scalars(q.limit(10)):
        out.append({"kind": "candidate", "id": c.id, "name": c.full_name, "archived": c.archived_at is not None})
    ucond = [c for c in ((User.phone == phone) if phone else None, (func.lower(User.email) == email) if email else None) if c is not None]
    for u in await db.scalars(select(User).where(or_(*ucond), User.kind == "staff").limit(5)):
        out.append({"kind": "staff", "id": u.id, "name": u.full_name, "archived": u.archived_at is not None or not u.is_active})
    if phone:
        for s in await db.scalars(select(Student).where(Student.phone == phone).limit(5)):
            out.append({"kind": "student", "id": s.id, "name": s.full_name, "archived": s.archived_at is not None})
    return out


# ---------- who ----------
async def owners(db: AsyncSession) -> list[int]:
    from app.modules.compliance.router import owner_ids
    return sorted(await owner_ids(db))


async def lead_of(db: AsyncSession, c: Candidate) -> list[int]:
    """Who runs this candidate: the card's responsible, else the vacancy's owner, else the methodist, else the owner."""
    if c.owner_id:
        return [c.owner_id]
    if c.vacancy_id:
        v = await db.get(Vacancy, c.vacancy_id)
        if v and v.owner_id:
            return [v.owner_id]
    from app.services.retention import methodists
    return (await methodists(db, c.branch_id))[:1] or await owners(db)


async def is_teacher_vacancy(db: AsyncSession, c: Candidate) -> bool:
    if not c.vacancy_id:
        return False
    v = await db.get(Vacancy, c.vacancy_id)
    if v is None or not v.role_id:
        return False
    return await db.scalar(select(Role.code).where(Role.id == v.role_id)) == "teacher"


# ---------- tasks ----------
async def task(db: AsyncSession, c: Candidate, sub: str, title: str, who: list[int], due: datetime | None = None,
               body: str | None = None, creator: int | None = None, extra: dict | None = None) -> Task | None:
    who = [u for u in dict.fromkeys(who) if u]
    if not who:
        return None
    if await db.scalar(select(Task.id).where(Task.auto_kind == "hiring", Task.link_type == "candidate", Task.link_id == c.id,
                                             Task.extra["hire"].astext == sub, Task.status.in_(OPEN), Task.archived_at.is_(None))):
        return None  # one open task of a kind per candidate
    own = await owners(db)
    t = Task(title=f"{title}: {c.full_name}"[:255], description=(body or "")[:4000] or None, creator_id=creator or (own[0] if own else who[0]),
             branch_id=c.branch_id, priority="normal", status=TaskStatus.NEW, due_at=due or add_work_hours(now(), 24),
             link_type="candidate", link_id=c.id, auto_kind="hiring", extra={"hire": sub, **(extra or {})})
    db.add(t)
    await db.flush()
    for uid in who:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", f"Новая задача: {t.title}", link=f"/tasks/{t.id}")
    return t


async def close_tasks(db: AsyncSession, c: Candidate, *subs: str) -> None:
    q = select(Task).where(Task.auto_kind == "hiring", Task.link_type == "candidate", Task.link_id == c.id, Task.status.in_(OPEN))
    for t in await db.scalars(q):
        if not subs or (t.extra or {}).get("hire") in subs:
            t.status, t.done_at = TaskStatus.DONE, now()


async def open_task(db: AsyncSession, c: Candidate, sub: str) -> Task | None:
    return await db.scalar(select(Task).where(Task.auto_kind == "hiring", Task.link_type == "candidate", Task.link_id == c.id,
                                              Task.extra["hire"].astext == sub, Task.status.in_(OPEN)).limit(1))


async def on_new(db: AsyncSession, c: Candidate, actor_id: int | None) -> None:
    await task(db, c, "review", "Разобрать отклик", await lead_of(db, c), add_work_hours(now(), 24), creator=actor_id)


# ---------- score sheets ----------
def form_for(cfg: dict, code: str | None) -> dict | None:
    return (cfg.get("forms") or {}).get(code or "")


async def default_form(db: AsyncSession, c: Candidate, kind: str) -> str:
    v = await db.get(Vacancy, c.vacancy_id) if c.vacancy_id else None
    teacher = await is_teacher_vacancy(db, c)
    if kind == "demo" and teacher:
        return "teacher_demo"
    if v and v.form_code:
        return v.form_code
    if teacher:
        return "teacher"
    code = await db.scalar(select(Role.code).where(Role.id == v.role_id)) if v and v.role_id else None
    return "office" if code in ("sales", "office_manager") else "other"


def total(answers: list[dict]) -> float:
    w = sum(max(0, float(a.get("weight") or 1)) for a in answers if a.get("score"))
    if not w:
        return 0.0
    return round(sum(float(a.get("weight") or 1) * int(a["score"]) for a in answers if a.get("score")) / w, 2)


async def refresh_score(db: AsyncSession, c: Candidate) -> None:
    vals = list(await db.scalars(select(InterviewScore.total).where(InterviewScore.candidate_id == c.id, InterviewScore.total > 0)))
    c.score = round(sum(vals) / len(vals), 2) if vals else None


async def busy(db: AsyncSession, user_ids: list[int], start: datetime, minutes: int, skip: int | None = None) -> list[str]:
    """Interviewers who teach or have another interview at that time."""
    from app.models.learning import Lesson, LessonStatus
    end = start + timedelta(minutes=minutes)
    out = []
    for uid in user_ids:
        les = await db.scalar(select(Lesson.id).where(
            or_(Lesson.teacher_id == uid, Lesson.actual_teacher_id == uid), Lesson.starts_at < end, Lesson.ends_at > start,
            Lesson.status != LessonStatus.CANCELLED).limit(1))
        q = select(Interview).where(Interview.status == "planned", Interview.starts_at < end, Interview.starts_at > start - timedelta(hours=4))
        other = [i for i in await db.scalars(q) if i.id != skip and uid in (i.interviewer_ids or [])
                 and i.starts_at + timedelta(minutes=i.minutes) > start]
        if les or other:
            out.append(await db.scalar(select(User.full_name).where(User.id == uid)) or f"#{uid}")
    return out


def fmt_when(dt: datetime) -> str:
    d = local(dt)
    return f"{d.day} {MONTHS[d.month - 1]} в {d:%H:%M}"


def render_text(body: str, values: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), body or "")


# ---------- the minutely job ----------
async def tick(db: AsyncSession) -> dict:
    """Stuck cards → a task to who runs the candidate; interviewers are reminded 3 hours before; a score sheet not filled
    2 hours after the interview → a task to that interviewer; the day before the internship ends → the mentor's task."""
    n = {"hang": 0, "remind": 0, "form": 0, "intern": 0}
    t_now = now()
    stages = {s.id: s for s in await db.scalars(select(HireStage))}
    for c in await db.scalars(select(Candidate).where(Candidate.archived_at.is_(None), Candidate.hang_noted_at.is_(None))):
        s = stages.get(c.stage_id)
        if not s or not s.hang_hours or s.kind != "work" or add_work_hours(c.stage_changed_at, s.hang_hours) > t_now:
            continue
        c.hang_noted_at = t_now
        if await task(db, c, f"hang:{s.code}", f"Карточка зависла на этапе «{s.name}»", await lead_of(db, c), add_work_hours(t_now, 8)):
            n["hang"] += 1
    for i in await db.scalars(select(Interview).where(Interview.status == "planned", Interview.reminded.is_(False),
                                                      Interview.starts_at <= t_now + timedelta(hours=3), Interview.starts_at > t_now)):
        i.reminded = True
        c = await db.get(Candidate, i.candidate_id)
        for uid in i.interviewer_ids or []:
            await notify_user(db, uid, "task", f"Через 3 часа собеседование: {c.full_name if c else ''} {fmt_when(i.starts_at)}"[:255],
                              link=f"/interviews?c={i.candidate_id}")
        n["remind"] += 1
    for i in await db.scalars(select(Interview).where(Interview.status.in_(("planned", "done")), Interview.asked_form.is_(False))):
        if i.starts_at + timedelta(minutes=i.minutes + 120) > t_now:
            continue
        i.asked_form = True
        c = await db.get(Candidate, i.candidate_id)
        if c is None or c.archived_at:
            continue
        done = set(await db.scalars(select(InterviewScore.user_id).where(InterviewScore.interview_id == i.id)))
        late = [u for u in i.interviewer_ids or [] if u not in done]
        if late and await task(db, c, f"form:{i.id}", "Заполнить анкету собеседования", late, add_work_hours(t_now, 4)):
            n["form"] += 1
    tomorrow = today() + timedelta(days=1)
    for c in await db.scalars(select(Candidate).where(Candidate.archived_at.is_(None), Candidate.intern_until.is_not(None),
                                                      Candidate.intern_until <= tomorrow, Candidate.hired_at.is_(None))):
        if stages.get(c.stage_id) and stages[c.stage_id].code == "intern" and c.mentor_id:
            if await task(db, c, "intern_end", "Итог стажировки", [c.mentor_id], add_work_hours(t_now, 24),
                          body="Короткая оценка стажёра в карточке кандидата, затем «Принять» или «Отказ»."):
                n["intern"] += 1
    await _retention(db)
    return n


async def _retention(db: AsyncSession) -> None:
    """Rejected candidates' personal data are removed after the school's period (ТЗ 15: «срок хранения»): the card stays
    for the funnel numbers, without the name, contacts, files' links and the hire-only data."""
    days = int((await config(db)).get("retention_days") or 0)
    if days <= 0:
        return
    lost = list(await db.scalars(select(HireStage.id).where(HireStage.kind == "lost")))
    cut = now() - timedelta(days=days)
    for c in await db.scalars(select(Candidate).where(Candidate.stage_id.in_(lost), Candidate.stage_changed_at < cut,
                                                      Candidate.phone.is_not(None)).limit(50)):
        c.full_name, c.phone, c.email, c.birth_date, c.district = f"Кандидат #{c.id}", None, None, None, None
        c.hire_data, c.salary_expect, c.experience, c.education, c.certificates = {}, None, [], [], None
        await event(db, c, "edit", "Личные данные удалены по сроку хранения")


# ---------- HR documents ----------
def _dir() -> str:
    return os.path.join(get_settings().storage_dir, "hr")


def template_key(kind: str) -> str:
    return f"hr_template_{kind}"


async def template(db: AsyncSession, kind: str) -> dict | None:
    row = await db.scalar(select(Setting).where(Setting.key == template_key(kind)))
    v = (row.value or {}).get("v") if row else None
    return v if isinstance(v, dict) and v.get("file") else None


async def template_bytes(db: AsyncSession, kind: str) -> bytes | None:
    t = await template(db, kind)
    if not t:
        return None
    path = os.path.join(_dir(), os.path.basename(t["file"]))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


async def save_template(db: AsyncSession, kind: str, raw: bytes, name: str, actor_id: int) -> dict:
    from app.services import contract_doc

    found = contract_doc.fields(raw)
    unknown = sorted(found - DOC_FIELDS)
    if unknown:
        raise contract_doc.TemplateError("Незнакомые поля в шаблоне: " + ", ".join("{{ %s }}" % u for u in unknown))
    if "employee_name" not in found:
        raise contract_doc.TemplateError("В шаблоне нет поля {{ employee_name }}")
    old = await template(db, kind) or {}
    version = int(old.get("version") or 0) + 1
    os.makedirs(_dir(), mode=0o700, exist_ok=True)
    file = f"{kind}-v{version}.docx"
    with open(os.path.join(_dir(), file), "wb") as f:
        f.write(raw)
    row = await db.scalar(select(Setting).where(Setting.key == template_key(kind)))
    if row is None:
        row = Setting(key=template_key(kind), value={})
        db.add(row)
    row.value, row.updated_by = {"v": {"version": version, "file": file, "name": name[:200], "uploaded_at": now().isoformat()}}, actor_id
    await db.flush()
    return row.value["v"]


async def next_number(db: AsyncSession, kind: str, year: int) -> tuple[int, str]:
    cfg = await config(db)
    seq = int(await db.scalar(select(func.max(HrDocument.seq)).where(HrDocument.kind == kind, HrDocument.year == year)) or 0) + 1
    fmt = cfg["numbering"].get(kind) or "{n}"
    return seq, fmt.replace("{n}", str(seq)).replace("{yy}", f"{year % 100:02d}").replace("{yyyy}", str(year))[:32]


def dmy(d: date | None) -> str:
    return d.strftime("%d.%m.%Y") if d else ""


def date_text(d: date | None) -> str:
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г." if d else ""


async def doc_values(db: AsyncSession, doc: HrDocument) -> tuple[dict[str, str], list[str]]:
    """The values of a document and the fields still missing."""
    from app.services import contract as contract_svc
    from app.services.study_reference import legal

    u = await db.get(User, doc.user_id) if doc.user_id else None
    c = await db.get(Candidate, doc.candidate_id) if doc.candidate_id else None
    b = await db.get(Branch, doc.branch_id) if doc.branch_id else None
    hd = {k: contract_svc.unseal(v) for k, v in ((c.hire_data if c else {}) or {}).items()}
    offer = (c.offer if c else None) or {}
    lg = await legal(db)
    pair = {"hire_order": "labour_contract", "labour_contract": "hire_order"}[doc.kind] if doc.kind in DOC_KINDS else None
    other = await db.scalar(select(HrDocument).where(HrDocument.kind == pair, HrDocument.candidate_id == doc.candidate_id,
                                                     HrDocument.status != "void").order_by(HrDocument.id.desc())) if pair and doc.candidate_id else None
    start = date.fromisoformat(offer["start"]) if offer.get("start") else None
    salary = int(offer.get("salary") or (u.salary if u else 0) or 0)
    scheme = offer.get("pay_scheme") or (u.pay_scheme if u else "rates")
    pay = {"salary": f"Оклад {salary:,} ₸ в месяц".replace(",", " "), "both": f"Оклад {salary:,} ₸ в месяц и ставки за уроки".replace(",", " "),
           "rates": "Ставки за проведённые уроки по положению школы"}.get(scheme, "")
    order, contract = (doc, other) if doc.kind == "hire_order" else (other, doc)
    v = {
        "doc_no": doc.number, "doc_date": dmy(doc.doc_date), "doc_date_text": date_text(doc.doc_date),
        "employee_name": (u.full_name if u else c.full_name if c else ""), "employee_phone": (u.phone if u else c.phone if c else "") or "",
        "employee_birth_date": dmy((u.birth_date if u else None) or (c.birth_date if c else None)),
        "employee_document": hd.get("doc") or "", "employee_iin": hd.get("iin") or "", "employee_address": hd.get("address") or "",
        "position": offer.get("position") or (u.position if u else "") or "", "branch_name": b.name if b else "",
        "branch_address": (b.address if b else "") or "", "hire_date": dmy(start), "hire_date_text": date_text(start),
        "pay_text": pay, "salary": f"{salary:,}".replace(",", " ") if salary else "",
        "probation": offer.get("probation") or "", "order_no": order.number if order else "", "order_date": dmy(order.doc_date) if order else "",
        "contract_no": contract.number if contract else "", "contract_date": dmy(contract.doc_date) if contract else "",
        "employer_name": lg.get("ip_name") or "", "director": lg.get("director") or "",
    }
    need = ["employee_name", "employee_document", "employee_iin", "employee_address", "position", "branch_name", "hire_date",
            "employer_name", "director"]
    return v, [k for k in need if not v.get(k)]
