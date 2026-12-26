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
    "employer": {"document": "", "reg": ""},  # the director's ID card and the IE registration, for the contracts' requisites
}
DOC_KINDS = {"hire_order": "Приказ о приёме на работу", "labour_contract": "Трудовой договор"}
DOC_FIELDS = {
    "doc_no", "doc_date", "doc_date_text", "doc_date_kk", "doc_date_en", "employee_name", "employee_short", "employee_name_en",
    "employee_document", "employee_iin", "employee_address", "employee_phone", "employee_birth_date", "employee_iban",
    "employee_country", "employee_country_en", "position", "branch_name", "branch_address", "branch_full", "branch_full_kk",
    "hire_date", "hire_date_text", "hire_date_kk", "pay_text", "pay_text_kk", "salary", "probation", "probation_kk", "probation_en",
    "term", "term_kk", "work_mode", "work_mode_kk", "order_no", "order_date", "contract_no", "contract_date", "contract_date_text",
    "contract_date_kk", "employer_name", "director", "employer_document", "employer_reg",
    # asked in «Принять» when the blank has them (the school's blanks differ by position)
    "work_time", "week_hours", "pay_amount", "trial_rate", "equipment_comp", "permit_until", "permit_no",
}
TERMS = {  # field -> how the wizard asks it
    "work_time": "text", "week_hours": "number", "pay_amount": "number", "trial_rate": "number", "equipment_comp": "number",
    "employee_name_en": "text", "employee_country": "text", "employee_country_en": "text", "permit_until": "date", "permit_no": "text",
}
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
MONTHS_KK = ("қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым", "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


# ---------- settings ----------
async def config(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == CFG))
    v = (row.value or {}).get("v") if row else None
    v = v if isinstance(v, dict) else {}
    out = {k: v.get(k, d) for k, d in DEFAULT_CFG.items()}
    out["messages"] = {**DEFAULT_CFG["messages"], **(v.get("messages") or {})}
    out["numbering"] = {**DEFAULT_CFG["numbering"], **(v.get("numbering") or {})}
    out["employer"] = {**DEFAULT_CFG["employer"], **(v.get("employer") or {})}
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


def template_key(kind: str, code: str | None = None) -> str:
    return f"hr_template_{kind}" + (f".{code}" if code else "")


CONTRACT_PREFIX = template_key("labour_contract") + "."
CODE = re.compile(r"^[a-z0-9_]{2,30}$")


async def template(db: AsyncSession, kind: str, code: str | None = None) -> dict | None:
    """A blank: the order has one, the labour contract has one per position (code) and maybe an old one without a code."""
    row = await db.scalar(select(Setting).where(Setting.key == template_key(kind, code)))
    v = (row.value or {}).get("v") if row else None
    return v if isinstance(v, dict) and v.get("file") else None


async def contracts(db: AsyncSession) -> list[dict]:
    rows = await db.scalars(select(Setting).where(Setting.key.startswith(CONTRACT_PREFIX)).order_by(Setting.key))
    out = []
    for r in rows:
        v = (r.value or {}).get("v")
        if isinstance(v, dict) and v.get("file") and not v.get("off"):
            out.append({**v, "code": r.key[len(CONTRACT_PREFIX):]})
    return sorted(out, key=lambda x: (x.get("title") or "").lower())


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-zа-яёәіңғүұқөһ]+", (text or "").lower()) if len(w) >= 4}


def pick_contract(items: list[dict], *texts: str | None) -> str | None:
    """The blank whose title fits the position best: «Преподаватель IELTS» → IELTS, «Преподаватель» → the teacher's."""
    have = set().union(*(_stems(t or "") for t in texts)) if texts else set()
    best, key = None, (0.0, 0)
    for t in items:
        st = _stems(t.get("title") or "")
        hit = len(st & have)
        if st and hit and (hit / len(st), hit) > key:
            best, key = t["code"], (hit / len(st), hit)
    return best


async def doc_template(db: AsyncSession, d: HrDocument) -> dict | None:
    if d.kind == "labour_contract" and d.template:
        return await template(db, d.kind, d.template) or await template(db, d.kind)
    return await template(db, d.kind)


async def template_bytes(db: AsyncSession, kind: str, code: str | None = None, t: dict | None = None) -> bytes | None:
    t = t or await template(db, kind, code)
    if not t:
        return None
    path = os.path.join(_dir(), os.path.basename(t["file"]))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


async def save_template(db: AsyncSession, kind: str, raw: bytes, name: str, actor_id: int, code: str | None = None,
                        title: str | None = None) -> dict:
    from app.services import contract_doc

    if code is not None and (kind != "labour_contract" or not CODE.match(code)):
        raise contract_doc.TemplateError("Код бланка: латинские буквы и цифры")
    found = contract_doc.fields(raw)
    unknown = sorted(found - DOC_FIELDS)
    if unknown:
        raise contract_doc.TemplateError("Незнакомые поля в шаблоне: " + ", ".join("{{ %s }}" % u for u in unknown))
    if "employee_name" not in found:
        raise contract_doc.TemplateError("В шаблоне нет поля {{ employee_name }}")
    old = await template(db, kind, code) or {}
    version = int(old.get("version") or 0) + 1
    os.makedirs(_dir(), mode=0o700, exist_ok=True)
    file = f"{kind}{'-' + code if code else ''}-v{version}.docx"
    with open(os.path.join(_dir(), file), "wb") as f:
        f.write(raw)
    key = template_key(kind, code)
    row = await db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        row = Setting(key=key, value={})
        db.add(row)
    v = {"version": version, "file": file, "name": name[:200], "uploaded_at": now().isoformat(), "fields": sorted(found)}
    if code:
        v["title"] = (title or old.get("title") or code).strip()[:120]
    row.value, row.updated_by = {"v": v}, actor_id
    await db.flush()
    return {**v, "code": code} if code else v


async def drop_contract(db: AsyncSession, code: str, actor_id: int) -> None:
    """A position's blank is switched off (the file and the documents already made from it stay)."""
    row = await db.scalar(select(Setting).where(Setting.key == template_key("labour_contract", code)))
    if row and isinstance((row.value or {}).get("v"), dict):
        row.value, row.updated_by = {"v": {**row.value["v"], "off": True}}, actor_id
        await db.flush()


async def next_number(db: AsyncSession, kind: str, year: int) -> tuple[int, str]:
    cfg = await config(db)
    seq = int(await db.scalar(select(func.max(HrDocument.seq)).where(HrDocument.kind == kind, HrDocument.year == year)) or 0) + 1
    fmt = cfg["numbering"].get(kind) or "{n}"
    return seq, fmt.replace("{n}", str(seq)).replace("{yy}", f"{year % 100:02d}").replace("{yyyy}", str(year))[:32]


def dmy(d: date | None) -> str:
    return d.strftime("%d.%m.%Y") if d else ""


def date_text(d: date | None) -> str:
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г." if d else ""


def date_kk(d: date | None) -> str:
    return f"{d.year} жылғы «{d.day:02d}» {MONTHS_KK[d.month - 1]}" if d else ""


def date_en(d: date | None) -> str:
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}" if d else ""


def months_ru(n: int) -> str:
    return f"{n} " + ("месяц" if n % 10 == 1 and n % 100 != 11 else "месяца" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "месяцев")


def short_name(full: str) -> str:
    """«Иванова Анна Сергеевна» → «Иванова А.С.»."""
    parts = (full or "").split()
    return (parts[0] + " " + "".join(p[0] + "." for p in parts[1:3])).strip() if parts else ""


def money(n: int | str | None) -> str:
    try:
        v = int(str(n).replace(" ", "")) if n not in (None, "") else 0
    except ValueError:
        return str(n)
    return f"{v:,}".replace(",", " ") if v else ""


async def doc_values(db: AsyncSession, doc: HrDocument) -> tuple[dict[str, str], list[str]]:
    """The values of a document and the fields of its blank still empty."""
    from app.services import contract as contract_svc
    from app.services.study_reference import legal

    u = await db.get(User, doc.user_id) if doc.user_id else None
    c = await db.get(Candidate, doc.candidate_id) if doc.candidate_id else None
    b = await db.get(Branch, doc.branch_id) if doc.branch_id else None
    hd = {k: contract_svc.unseal(v) for k, v in ((c.hire_data if c else {}) or {}).items()}
    offer = (c.offer if c else None) or {}
    terms = offer.get("terms") or {}
    lg = await legal(db)
    emp = (await config(db))["employer"]
    pair = {"hire_order": "labour_contract", "labour_contract": "hire_order"}[doc.kind] if doc.kind in DOC_KINDS else None
    other = await db.scalar(select(HrDocument).where(HrDocument.kind == pair, HrDocument.candidate_id == doc.candidate_id,
                                                     HrDocument.status != "void").order_by(HrDocument.id.desc())) if pair and doc.candidate_id else None
    start = date.fromisoformat(offer["start"]) if offer.get("start") else None
    salary = int(offer.get("salary") or (u.salary if u else 0) or 0)
    scheme = offer.get("pay_scheme") or (u.pay_scheme if u else "rates")
    pay = {"salary": f"оклад {money(salary)} тенге в месяц", "both": f"оклад {money(salary)} тенге в месяц и ставки по трудовому договору",
           "rates": "согласно трудовому договору"}.get(scheme, "")
    pay_kk = {"salary": f"айына {money(salary)} теңге", "both": f"айына {money(salary)} теңге және еңбек шарты бойынша мөлшерлемелер",
              "rates": "еңбек шартына сәйкес"}.get(scheme, "")
    order, contract = (doc, other) if doc.kind == "hire_order" else (other, doc)
    pm = offer.get("probation_months")
    pm = int(pm) if isinstance(pm, int) or (isinstance(pm, str) and pm.isdigit()) else None
    if pm is None:  # an offer made before the months were asked
        m = re.search(r"\d+", offer.get("probation") or "")
        pm = int(m.group()) if m else (0 if "без" in (offer.get("probation") or "") else None)
    part = terms.get("work_mode") == "part"
    wt = (terms.get("work_time") or "").strip()
    until = date.fromisoformat(terms["term_until"]) if terms.get("term_until") else None
    bname = b.name if b else ""
    addr = (b.address if b else "") or ""
    name = (u.full_name if u else c.full_name if c else "") or ""
    v = {
        "doc_no": doc.number, "doc_date": dmy(doc.doc_date), "doc_date_text": date_text(doc.doc_date),
        "doc_date_kk": date_kk(doc.doc_date), "doc_date_en": date_en(doc.doc_date),
        "employee_name": name, "employee_short": short_name(name), "employee_name_en": terms.get("employee_name_en") or "",
        "employee_phone": (u.phone if u else c.phone if c else "") or "",
        "employee_birth_date": dmy((u.birth_date if u else None) or (c.birth_date if c else None)),
        "employee_document": hd.get("doc") or "", "employee_iin": hd.get("iin") or "", "employee_address": hd.get("address") or "",
        "employee_iban": hd.get("iban") or "", "employee_country": terms.get("employee_country") or "",
        "employee_country_en": terms.get("employee_country_en") or "",
        "position": offer.get("position") or (u.position if u else "") or "", "branch_name": f"«{bname}»" if bname else "",
        "branch_address": addr, "branch_full": f"филиал «{bname}», {addr}".rstrip(", ") if bname else "",
        "branch_full_kk": f"«{bname}» филиалы, {addr}".rstrip(", ") if bname else "",
        "hire_date": dmy(start), "hire_date_text": date_text(start), "hire_date_kk": date_kk(start),
        "pay_text": pay, "pay_text_kk": pay_kk, "salary": money(salary),
        "probation": "" if pm is None else months_ru(pm) if pm else "без испытательного срока",
        "probation_kk": "" if pm is None else f"{pm} ай" if pm else "сынақ мерзімінсіз",
        "probation_en": "" if pm is None else (f"{pm} month" + ("s" if pm > 1 else "")) if pm else "none",
        "term": (f"на определённый срок по {date_text(until)} (пп. 2 п. 1 ст. 30 ТК РК)" if until
                 else "на неопределённый срок (пп. 1 п. 1 ст. 30 ТК РК)"),
        "term_kk": (f"белгілі бір мерзімге, {date_kk(until)} дейін (ҚР ЕК 30-бабы 1-тармағының 2) тармақшасы)" if until
                    else "белгісіз мерзімге (ҚР ЕК 30-бабы 1-тармағының 1) тармақшасы)"),
        "work_mode": ("неполный рабочий день" if part else "полный рабочий день") + (f", {wt}" if wt else ""),
        "work_mode_kk": ("толық емес жұмыс күні" if part else "толық жұмыс күні") + (f", {wt}" if wt else ""),
        "work_time": wt, "week_hours": str(terms.get("week_hours") or ""),
        "pay_amount": money(terms.get("pay_amount")), "trial_rate": money(terms.get("trial_rate")),
        "equipment_comp": money(terms.get("equipment_comp")),
        "permit_until": dmy(date.fromisoformat(terms["permit_until"])) if terms.get("permit_until") else "",
        "permit_no": terms.get("permit_no") or "",
        "order_no": order.number if order else "", "order_date": dmy(order.doc_date) if order else "",
        "contract_no": contract.number if contract else "", "contract_date": dmy(contract.doc_date) if contract else "",
        "contract_date_text": date_text(contract.doc_date) if contract else "", "contract_date_kk": date_kk(contract.doc_date) if contract else "",
        "employer_name": lg.get("ip_name") or "", "director": lg.get("director") or "",
        "employer_document": (emp.get("document") or "").strip(), "employer_reg": (emp.get("reg") or "").strip(),
    }
    t = await doc_template(db, doc)
    need = t.get("fields") if t and t.get("fields") else ["employee_name", "employee_document", "employee_iin", "employee_address",
                                                          "position", "branch_name", "hire_date", "employer_name", "director"]
    return v, [k for k in need if not v.get(k)]


async def ready(db: AsyncSession, d: HrDocument) -> bool:
    _, missing = await doc_values(db, d)
    return not missing and bool(await doc_template(db, d))


TITLES = {"teacher": "Преподаватель", "ielts": "Преподаватель IELTS", "native": "Носитель языка", "office": "Офис-менеджер",
          "methodist": "Методист", "sales": "Менеджер отдела продаж", "video": "Видеограф", "smm": "SMM-специалист",
          "target": "Таргетолог", "cleaner": "Уборщик помещений"}


async def load_templates(db: AsyncSession, path: str, commit: bool) -> None:
    """`python -m app.jobs hr-templates-preview|fix DIR`: order.docx is the order's blank, <code>.docx a position's
    contract (titles.json {code: title} for codes not in TITLES). The files themselves stay out of the repository."""
    import json
    from pathlib import Path

    from app.services import contract_doc

    p = Path(path)
    titles = {**TITLES, **(json.loads((p / "titles.json").read_text(encoding="utf-8")) if (p / "titles.json").is_file() else {})}
    ok = bad = 0
    for f in sorted(p.glob("*.docx")):
        raw = f.read_bytes()
        code = None if f.stem == "order" else f.stem.lower()
        kind = "hire_order" if code is None else "labour_contract"
        found = contract_doc.fields(raw)
        unknown = sorted(found - DOC_FIELDS)
        old = await template(db, kind, code)
        name = "приказ" if code is None else f"{code} «{titles.get(code, code)}»"
        if unknown or "employee_name" not in found or (code and not CODE.match(code)):
            bad += 1
            print(f"ОШИБКА {f.name}: {'незнакомые поля ' + ', '.join(unknown) if unknown else 'нет employee_name или плохой код'}")
            continue
        ok += 1
        print(f"{name}: полей {len(found)}, {'заменит версию ' + str(old['version']) if old else 'новый'}")
        if commit:
            await save_template(db, kind, raw, f.name, None, code, titles.get(code, code) if code else None)
    print(f"Бланков {ok}, с ошибками {bad}.")
    if commit:
        await db.commit()
        print("Загружено.")
