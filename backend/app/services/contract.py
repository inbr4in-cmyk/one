"""Student contracts (owner's ТЗ 15.12.2026; owner 17.12.2026: automatically for every student, old ones too).

Number. 2026 continues the numbers typed in the cards (the last one was 121, the next 122). From 2027 the counter starts
again from 1 every year (just 1, 2, 3: the year is seen in the date); a number repeats only across years.
A number already in the card is kept. A phone number typed into the field by mistake is replaced.

Date. The card's «Дата договора»; else «Дата начала обучения в школе»; else the first day in a group; else the day the
student was registered in the program.

The PDF is filled from the owner's Word template (uploaded in «Договоры», never kept in the code). Everything that is
not known yet stays as a blank line to fill by hand, and the contract shows «Ждёт данных» with the list of what is missing.
"""
import hashlib
import os
import re
from datetime import date, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import _fernet
from app.models import (Branch, Contract, Group, GroupMember, Lesson, Level, Payment, ScheduleRule, Setting, Student,
                        StudentGuardian, SubscriptionPackage, User)
from app.models.learning import LessonStatus, StudentStatus
from app.services import contract_doc
from app.services.clock import local, local_day_start, now, today
from app.services.study_reference import DAYS, MONTHS, SERVICE_LEVEL, active_groups, looks_like_phone

TEMPLATE = "contract_template"
FIRST_RESET_YEAR = 2027  # owner: «с нового года договор номер начинается с 1»
SKIP_STATUSES = (StudentStatus.LEAD, StudentStatus.TRIAL)  # no contract before the student really starts
_SEALED = "enc1:"
RELATIONS = {"мама": "Мать", "мать": "Мать", "папа": "Отец", "отец": "Отец", "опекун": "Опекун", "бабушка": "Бабушка",
             "дедушка": "Дедушка", "тётя": "Тётя", "тетя": "Тётя", "дядя": "Дядя", "брат": "Брат", "сестра": "Сестра"}
FORMAT = {"group": "Группа", "duo": "Вдвоём", "individual": "Индивидуально"}
MISSING_TEXT = {
    "student_birth_date": "дата рождения ученика", "customer_name": "ФИО заказчика", "customer_iin": "ИИН заказчика",
    "customer_document": "документ заказчика", "customer_address": "адрес заказчика", "customer_phone": "телефон заказчика",
    "customer_relation": "кем приходится ученику", "branch": "филиал", "level": "уровень", "group": "группа с расписанием",
    "payment": "оплата курса", "book": "учебник: платный, бесплатный или не нужен", "template": "шаблон договора",
}


# ---------- numbers ----------
def plain_seq(no: str | None) -> int | None:
    """«122» → 122. A phone number or a text is not a counter value."""
    s = (no or "").strip()
    return int(s) if s.isdigit() and len(s) <= 6 else None


def bad_number(no: str | None) -> bool:
    s = re.sub(r"\D", "", no or "")
    return bool(no) and len(s) >= 10  # a phone number typed into the field


def number_text(year: int, seq: int) -> str:
    return str(seq)  # owner 17.12.2026: just 1, 2, 3 — the year is seen in the contract's date


async def next_seq(db: AsyncSession, year: int) -> int:
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 1_765_001})
    top = await db.scalar(select(func.max(Contract.seq)).where(Contract.year == year)) or 0
    if year < FIRST_RESET_YEAR:  # the numbers typed in the cards before contracts existed
        for no in await db.scalars(select(Student.contract_no).where(Student.contract_no.is_not(None))):
            v = plain_seq(no)
            if v and v > top:
                top = v
    return top + 1


async def start_date(db: AsyncSession, s: Student) -> tuple[date, str]:
    if s.contract_date:
        return s.contract_date, "card"
    if s.study_start:
        return s.study_start, "study_start"
    first = await db.scalar(select(func.min(GroupMember.joined_on)).where(GroupMember.student_id == s.id))
    if first:
        return first, "first_group"
    return local(s.created_at).date(), "registered"


async def ensure(db: AsyncSession, s: Student, actor_id: int | None = None) -> Contract | None:
    """The student's contract, created with a number and a date when he has none. Never a second one."""
    c = await db.scalar(select(Contract).where(Contract.student_id == s.id))
    if c is not None or s.status in SKIP_STATUSES or s.archived_at is not None:
        return c
    d, source = await start_date(db, s)
    year = today().year
    no = (s.contract_no or "").strip() or None
    seq = None
    if no and not bad_number(no) and not await db.scalar(select(Contract.id).where(Contract.number == no, Contract.year == year)):
        seq = plain_seq(no)
        if seq and year >= FIRST_RESET_YEAR:
            seq = None  # an old number from 2026 typed in the card: kept as it is, outside the new year's counter
    else:
        seq = await next_seq(db, year)
        no = number_text(year, seq)
    c = Contract(student_id=s.id, branch_id=s.branch_id, number=no, year=year, seq=seq, contract_date=d, date_source=source,
                 created_by=actor_id, status="waiting", customer={}, data={}, missing=[])
    db.add(c)
    s.contract_no = no
    if not s.contract_date:
        s.contract_date = d
    await db.flush()
    return c


async def backfill(db: AsyncSession, commit: bool) -> dict:
    """Owner 17.12.2026: every student without a contract gets one. Oldest first, so the numbers follow the dates."""
    have = set(await db.scalars(select(Contract.student_id)))
    rows = [s for s in await db.scalars(select(Student).where(Student.archived_at.is_(None), Student.status.not_in(SKIP_STATUSES)))
            if s.id not in have]
    dated = []
    for s in rows:
        d, src = await start_date(db, s)
        dated.append((d, s.id, s, src))
    dated.sort(key=lambda x: (x[0], x[1]))
    out = {"students": len(dated), "kept": 0, "new": 0, "phone_fixed": 0, "by_source": {}, "first": None, "last": None}
    for d, _, s, src in dated:
        old = s.contract_no
        c = await ensure(db, s)
        out["by_source"][src] = out["by_source"].get(src, 0) + 1
        if old and c.number == old.strip():
            out["kept"] += 1
        else:
            out["new"] += 1
            out["first"] = out["first"] or c.number
            out["last"] = c.number
            if old and bad_number(old):
                out["phone_fixed"] += 1
    if commit:
        await db.commit()
    else:
        await db.rollback()
    out["saved"] = commit
    return out


# ---------- template ----------
def _dir() -> str:
    return os.path.join(get_settings().storage_dir, "contracts")


async def template(db: AsyncSession) -> dict | None:
    row = await db.scalar(select(Setting).where(Setting.key == TEMPLATE))
    v = (row.value or {}).get("v") if row else None
    return v if isinstance(v, dict) and v.get("file") else None


async def template_bytes(db: AsyncSession) -> tuple[bytes, int] | None:
    t = await template(db)
    if not t:
        return None
    path = os.path.join(_dir(), os.path.basename(t["file"]))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read(), int(t.get("version") or 1)


async def save_template(db: AsyncSession, raw: bytes, name: str, actor_id: int) -> dict:
    unknown = contract_doc.check(raw)
    if unknown:
        raise contract_doc.TemplateError("Незнакомые поля в шаблоне: " + ", ".join("{{ %s }}" % u for u in unknown))
    old = await template(db) or {}
    version = int(old.get("version") or 0) + 1
    os.makedirs(_dir(), mode=0o700, exist_ok=True)
    file = f"template-v{version}.docx"
    with open(os.path.join(_dir(), file), "wb") as f:
        f.write(raw)
    row = await db.scalar(select(Setting).where(Setting.key == TEMPLATE))
    if row is None:
        row = Setting(key=TEMPLATE, value={})
        db.add(row)
    row.value, row.updated_by = {"v": {"version": version, "file": file, "name": name[:200], "uploaded_at": now().isoformat()}}, actor_id
    await db.flush()
    return row.value["v"]


# ---------- the customer's private data ----------
def seal(v: str) -> str:
    return _SEALED + _fernet().encrypt(v.encode()).decode()


def unseal(v: str | None) -> str | None:
    if not v:
        return None
    return _fernet().decrypt(v[len(_SEALED):].encode()).decode() if v.startswith(_SEALED) else v


def iin_ok(v: str) -> bool:
    """Kazakhstan ИИН: 12 digits with the check digit."""
    if not re.fullmatch(r"\d{12}", v):
        return False
    d = [int(x) for x in v]
    k = sum(d[i] * (i + 1) for i in range(11)) % 11
    if k == 10:
        k = sum(d[i] * ((i + 2) % 11 or 11) for i in range(11)) % 11
        if k == 10:
            return False
    return k == d[11]


# ---------- values ----------
def money(v) -> str:
    return f"{int(round(float(v or 0))):,}".replace(",", " ")


def dmy(d: date | None) -> str:
    return f"{d:%d.%m.%Y}" if d else ""


def date_text(d: date | None) -> str:
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г." if d else ""


def age(birth: date | None) -> int | None:
    if not birth:
        return None
    t = today()
    return t.year - birth.year - ((t.month, t.day) < (birth.month, birth.day))


async def _customer(db: AsyncSession, s: Student, c: Contract) -> dict:
    own = c.customer or {}
    adult = (age(s.birth_date) or 0) >= 18
    g = (await db.execute(select(User.full_name, User.phone, StudentGuardian.relation, StudentGuardian.whatsapp)
                          .join(StudentGuardian, StudentGuardian.user_id == User.id)
                          .where(StudentGuardian.student_id == s.id).order_by(StudentGuardian.id).limit(1))).first()
    known = s.birth_date is not None and s.birth_date <= today()
    if known:
        # Owner 18.12.2026: by the age, not by hand: 18 and older is the customer himself, younger is the parent
        own = {k: v for k, v in own.items() if k in ("phone", "relation", "name")} if not adult else {}
        if not adult and own.get("name") == s.full_name:
            own = {}
    if (adult and known) or (not known and own.get("self")) or (adult and not own.get("name")):
        base = {"name": s.full_name, "phone": s.phone, "relation": "сам Ученик", "self": True}
    elif g is not None:
        base = {"name": g[0], "phone": g[1] or g[3], "relation": RELATIONS.get((g[2] or "").strip().lower(), (g[2] or "").strip() or None)}
    else:
        base = {"name": None, "phone": None, "relation": None}
    name = (own.get("name") or base["name"] or "").strip()
    if name and (looks_like_phone(name) or name.lower() in RELATIONS or name.lower().startswith("родитель")):
        name = ""  # «мама», «Родитель — Иванов…», a phone number: not a person's name
    return {"name": name, "phone": (own.get("phone") or base["phone"] or "").strip(),
            "relation": (own.get("relation") or base["relation"] or "").strip(), "self": bool(base.get("self") or own.get("self")),
            "iin": unseal(own.get("iin")) or "", "document": (own.get("document") or "").strip(),
            "address": (own.get("address") or "").strip(), "by_age": known}


async def _course(db: AsyncSession, s: Student) -> tuple[Payment | None, SubscriptionPackage | None, Payment | None]:
    p = await db.scalar(select(Payment).where(Payment.student_id == s.id, Payment.category == "course", Payment.lessons > 0,
                                              Payment.refunded < func.greatest(Payment.amount, 1))
                        .order_by(Payment.paid_at.desc(), Payment.id.desc()).limit(1))
    if p is None:
        return None, None, None
    pkg = await db.get(SubscriptionPackage, p.package_id) if p.package_id else None
    book = await db.scalar(select(Payment).where(Payment.student_id == s.id, Payment.category == "book", Payment.amount > 0,
                                                 Payment.paid_at >= p.paid_at - timedelta(days=7),
                                                 Payment.paid_at <= p.paid_at + timedelta(days=7)).order_by(Payment.id).limit(1))
    return p, pkg, book


async def values(db: AsyncSession, c: Contract, s: Student) -> tuple[dict[str, str], list[str]]:
    v: dict[str, str] = {}
    missing: list[str] = []
    cust = await _customer(db, s, c)
    v["contract_no"], v["contract_date_text"] = c.number, date_text(c.contract_date)
    v["student_name"], v["student_birth_date"] = s.full_name, dmy(s.birth_date)
    if not s.birth_date or s.birth_date > today():
        missing.append("student_birth_date")
        v["student_birth_date"] = ""
    # owner 18.12.2026: no ИИН, document or address in the contract any more; they stay blank lines if the template has them
    for k in ("name", "phone", "relation", "iin", "document", "address"):
        v[f"customer_{k}"] = cust[k]
        if not cust[k] and k in ("name", "phone", "relation"):
            missing.append(f"customer_{k}")
    v["consent_on_behalf"] = "от своего имени," if cust["self"] else f"как законный представитель Ученика: {s.full_name},"
    br = await db.get(Branch, s.branch_id)
    if br is None:
        missing.append("branch")
    else:
        v["branch_name"] = br.name
        v["branch_address"] = ", ".join(x for x in ((br.address or "").strip(), f"{br.floor} этаж" if br.floor else "") if x)
    groups = await active_groups(db, s.id)
    g: Group | None = groups[0] if groups else None
    lvl_id = g.level_id if g and g.level_id else s.level_id
    lvl = await db.get(Level, lvl_id) if lvl_id else None
    if lvl is not None and not SERVICE_LEVEL.search(lvl.name or ""):
        v["level_name"] = lvl.name
    elif lvl is None:
        missing.append("level")
    v["format_name"] = FORMAT.get(g.kind if g else "", "") if g else ""
    if g is None:
        missing.append("group")
    else:
        d = today()
        rules = list(await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id, ScheduleRule.archived_at.is_(None),
                                                                ScheduleRule.valid_from <= d,
                                                                or_(ScheduleRule.valid_to.is_(None), ScheduleRule.valid_to >= d))))
        parts = [f"{', '.join(DAYS[w].lower() for w in sorted(r.weekdays) if 0 <= w < 7)}, {r.start_time:%H:%M}–{r.end_time:%H:%M}" for r in rules]
        v["group_schedule"] = f"{g.name}: {'; '.join(dict.fromkeys(parts))}" if parts else g.name
        if rules:
            r = rules[0]
            mins = (r.end_time.hour * 60 + r.end_time.minute) - (r.start_time.hour * 60 + r.start_time.minute)
            v["lesson_minutes"] = str(mins) if mins > 0 else ""
    p, pkg, book = await _course(db, s)
    if p is None:
        missing.append("payment")
    else:
        lessons = int(p.lessons or 0)
        v["lessons_count"] = str(lessons)
        v["package_name"] = (pkg.name if pkg else "1 месяц" if lessons == 12 else f"Абонемент на {lessons} уроков")
        course = float(p.amount or 0)
        book_kind = c.book_kind or ("paid" if book is not None else None)
        book_sum = float(book.amount) if book is not None and book_kind == "paid" else 0.0
        total = course + book_sum
        list_price = round((course + float(p.discount or 0) + book_sum) / 100) * 100
        v["course_amount"], v["total_amount"] = money(course), money(total)
        v["list_price"], v["discount_amount"] = money(list_price), money(max(0, list_price - total))
        if g is not None:
            start = max(local(p.paid_at).date(), await db.scalar(select(func.min(GroupMember.joined_on)).where(
                GroupMember.student_id == s.id, GroupMember.group_id == g.id)) or date.min)
            ls = list(await db.scalars(select(Lesson.starts_at).where(Lesson.group_id == g.id, Lesson.status != LessonStatus.CANCELLED,
                                                                     Lesson.starts_at >= local_day_start(start))
                                       .order_by(Lesson.starts_at).limit(max(1, lessons))))
            v["first_lesson_date"] = dmy(local(ls[0]).date()) if ls else ""
            end = p.valid_to or (local(ls[-1]).date() if len(ls) >= lessons and ls else None)
            v["end_date"] = dmy(end)
    book_kind = c.book_kind or ("paid" if book is not None else None)
    book_sum = float(book.amount) if book is not None and book_kind == "paid" else 0.0
    bname = f"«{lvl.name}»" if lvl is not None and not SERVICE_LEVEL.search(lvl.name or "") else "Школы"
    if book_kind == "paid":
        v["book_text"] = f"{bname}, платный: {money(book_sum)} тенге".strip(", ") if book_sum else f"{bname}, платный".strip(", ")
        v["book_clause"] = (f"Учебник {bname} платный, его стоимость {money(book_sum)} тенге. Она оплачивается отдельно от стоимости "
                            "обучения и указана в разделе 1.")
    elif book_kind == "free":
        v["book_text"] = f"{bname}, бесплатно".strip(", ")
        v["book_clause"] = f"Учебник {bname} выдаётся Ученику без дополнительной платы. Если учебник утерян, новый приобретается по действующей цене Школы."
    elif book_kind == "none":
        v["book_text"] = "не выдаётся"
        v["book_clause"] = "Учебник по этому договору не выдаётся. При необходимости он приобретается по действующей цене Школы."
    else:
        missing.append("book")
    v["photo_yes"] = "☒" if c.photo_ok is True else "☐"
    v["photo_no"] = "☒" if c.photo_ok is False else "☐"
    v["customer_signature"] = (f"Подписано {dmy(local(c.signed_at).date())}" if c.signed_at else
                               "Подпись: ____________________   /______________________/")
    return v, missing


async def refresh(db: AsyncSession, c: Contract, s: Student) -> tuple[dict[str, str], list[str]]:
    """Values for the PDF (frozen ones for a signed contract) and the status that follows from them."""
    if c.status in ("signed", "terminated") and c.data:
        return c.data, list(c.missing or [])
    v, missing = await values(db, c, s)
    if await template(db) is None:
        missing.append("template")
    c.missing = missing
    c.status = "waiting" if missing else "ready"
    return v, missing


def pdf_hash(pdf: bytes) -> str:
    return hashlib.sha256(pdf).hexdigest()
