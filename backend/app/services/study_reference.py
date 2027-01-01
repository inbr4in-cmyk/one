"""«Справка об обучении» (owner's ТЗ, 15–17.12.2026): what goes into it, what is missing, the number and the PDF.

The data comes from the student's card, his groups and his branch; the name of the IP and the director from the
setting «school_legal». A справка is one A4 page; the director signs and stamps it on paper (no pictures of them)."""
import re
from datetime import date

import pymupdf
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Branch, Group, GroupMember, Level, ScheduleRule, Setting, Student, StudyReference
from app.models.learning import StudentStatus
from app.services.certificate_pdf import ASSETS as _CERT_ASSETS
from app.services.clock import now, today

ASSETS = _CERT_ASSETS.parent / "reference"
LEGAL = "school_legal"
DEFAULT_PURPOSE = "по месту требования"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
SERVICE_LEVEL = re.compile(r"indiv|инд", re.I)  # «indiv 55», «indiv ielts»: a working name, never printed
STATUS_TEXT = {StudentStatus.FROZEN: "Ученик на паузе", StudentStatus.LEFT: "Ученик ушёл", StudentStatus.FINISHED: "Ученик закончил обучение",
               StudentStatus.LEAD: "Это лид, ученик ещё не начал учиться", StudentStatus.TRIAL: "Ученик ещё не начал учиться",
               StudentStatus.WAITING: "У ученика нет группы"}


def date_words(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year} г."


async def legal(db: AsyncSession) -> dict:
    s = await db.scalar(select(Setting).where(Setting.key == LEGAL))
    v = (s.value or {}).get("v") if s else None
    v = v if isinstance(v, dict) else {}
    return {"ip_name": (v.get("ip_name") or "").strip(), "director": (v.get("director") or "").strip()}


async def save_legal(db: AsyncSession, ip_name: str, director: str, actor_id: int) -> dict:
    s = await db.scalar(select(Setting).where(Setting.key == LEGAL))
    if s is None:
        s = Setting(key=LEGAL, value={"v": {}})
        db.add(s)
    s.value, s.updated_by = {"v": {"ip_name": ip_name.strip(), "director": director.strip()}}, actor_id
    await db.flush()
    return await legal(db)


async def active_groups(db: AsyncSession, student_id: int) -> list[Group]:
    d = today()
    return list(await db.scalars(
        select(Group).join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.student_id == student_id, GroupMember.joined_on <= d, or_(GroupMember.left_on.is_(None), GroupMember.left_on > d),
               Group.kind != "club", Group.archived_at.is_(None))
        .order_by(GroupMember.joined_on)))


async def first_joined(db: AsyncSession, student_id: int) -> date | None:
    return await db.scalar(select(func.min(GroupMember.joined_on)).where(GroupMember.student_id == student_id))


async def study_start(db: AsyncSession, s: Student) -> tuple[date | None, bool, date | None]:
    """(date, confirmed, hint). A student from the old CRM has a «joined» date that may be the day of the move: it is
    only a hint until a person confirms it. For the others the first group's day is the start."""
    hint = await first_joined(db, s.id)
    if s.study_start and (s.study_start_ok or s.source != "import"):
        return s.study_start, True, hint
    if s.source == "import":
        return None, False, s.study_start or hint
    return hint, hint is not None, hint


async def _schedule(db: AsyncSession, groups: list[Group]) -> str:
    d, parts = today(), []
    for g in groups:
        for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id, ScheduleRule.archived_at.is_(None),
                                                             ScheduleRule.valid_from <= d,
                                                             or_(ScheduleRule.valid_to.is_(None), ScheduleRule.valid_to >= d))):
            days = ", ".join(DAYS[w] for w in sorted(r.weekdays) if 0 <= w < 7)
            parts.append(f"{days} {r.start_time:%H:%M}–{r.end_time:%H:%M}")
    return "; ".join(dict.fromkeys(parts))


def looks_like_phone(name: str) -> bool:
    digits = sum(ch.isdigit() for ch in name or "")
    return digits >= 6 or not re.search(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]", name or "")


async def gather(db: AsyncSession, s: Student, *, group_ids: list[int] | None = None, level_id: int | None = None,
                 with_birth: bool = True, with_schedule: bool = True, purpose: str = DEFAULT_PURPOSE) -> dict:
    """Everything the справка would say, plus `blocks` (cannot be issued), `missing` (a person fills it in) and
    `warnings` (shown, do not stop it)."""
    blocks, missing, warnings = [], [], []
    if s.archived_at is not None:
        blocks.append("Ученик в архиве")
    elif s.status != StudentStatus.ACTIVE:
        blocks.append(STATUS_TEXT.get(s.status, "Ученик сейчас не учится"))
    if looks_like_phone(s.full_name):
        blocks.append("Вместо ФИО в карточке номер телефона: исправьте ФИО")
    lg = await legal(db)
    if not lg["ip_name"] or not lg["director"]:
        blocks.append("Нет названия ИП и ФИО руководителя: их вводит директор в журнале справок")
    all_groups = await active_groups(db, s.id)
    groups = [g for g in all_groups if not group_ids or g.id in group_ids] or all_groups
    if not groups:
        blocks.append("У ученика нет действующей группы")
    levels = {lv.id: lv for lv in await db.scalars(select(Level).where(Level.id.in_({g.level_id for g in groups if g.level_id} or {0})))}
    level = await db.get(Level, level_id) if level_id else None
    if level is None:
        names = [levels[g.level_id].name for g in groups if g.level_id in levels]
        clean = [n for n in names if not SERVICE_LEVEL.search(n)]
        if names and not clean:
            missing.append("level")  # only a working name like «indiv 55»: a person picks the real level
        level_name = ", ".join(dict.fromkeys(clean))
    else:
        level_name = level.name
    if with_birth:
        if s.birth_date is None:
            missing.append("birth_date")
        elif (today() - s.birth_date).days < 3 * 365:
            missing.append("birth_date")  # younger than 3: a typing mistake
    if s.gender not in ("m", "f"):
        missing.append("gender")
    start, ok, hint = await study_start(db, s)
    if not ok or start is None:
        missing.append("study_start")
    if (s.money_balance or 0) < 0 or (s.lessons_left or 0) < 0:
        warnings.append("У ученика долг по оплате. В справку он не попадёт")
    branch = await db.get(Branch, s.branch_id)
    addr = ", ".join(x for x in ((branch.address or "").strip() if branch else "", f"{branch.floor} этаж" if branch and branch.floor else "") if x)
    individual = bool(groups) and all(g.kind == "individual" for g in groups)
    data = {
        "ip_name": lg["ip_name"], "director": lg["director"],
        "branch": branch.name if branch else "", "address": addr, "phone": (branch.phone or "").strip() if branch else "",
        "full_name": " ".join((s.full_name or "").split()), "gender": s.gender,
        "birth": date_words(s.birth_date) if with_birth and s.birth_date else None,
        "start": date_words(start) if start else None, "start_iso": start.isoformat() if start else None,
        "level": level_name, "groups": ", ".join(g.name for g in groups),
        "schedule": (await _schedule(db, groups)) if with_schedule else "",
        "form": "очная, индивидуальная" if individual else "очная, групповая",
        "purpose": (purpose or DEFAULT_PURPOSE).strip()[:255],
    }
    return {"data": data, "blocks": blocks, "missing": list(dict.fromkeys(missing)), "warnings": warnings,
            "groups": [{"id": g.id, "name": g.name, "level": levels[g.level_id].name if g.level_id in levels else None,
                        "picked": g in groups} for g in all_groups],
            "study_start_hint": hint.isoformat() if hint else None}


async def assign_number(db: AsyncSession, ref: StudyReference) -> None:
    """С-2026-0001: one count for both branches, from 1 every year; two at the same moment never share a number."""
    year = today().year
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"study-ref-{year}"))))
    seq = (await db.scalar(select(func.max(StudyReference.seq)).where(StudyReference.year == year)) or 0) + 1
    ref.year, ref.seq, ref.number, ref.issued_at = year, seq, f"С-{year}-{seq:04d}", now()
    ref.data = {**ref.data, "number": ref.number, "date": date_words(today())}


# ---------- PDF ----------
W, H = 595.28, 841.89
M = 64


def render(d: dict) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    reg, bold = str(ASSETS / "fonts" / "LiberationSerif-Regular.ttf"), str(ASSETS / "fonts" / "LiberationSerif-Bold.ttf")
    page.insert_font(fontname="r", fontfile=reg)
    page.insert_font(fontname="b", fontfile=bold)
    page.insert_image(pymupdf.Rect(W / 2 - 80, 40, W / 2 + 80, 93), filename=str(ASSETS / "logo.png"), keep_proportion=True)

    def box(y: float, text: str, size: float = 12, font: str = "r", align: int = 0, h: float = 200) -> float:
        r = pymupdf.Rect(M, y, W - M, y + h)
        rest = page.insert_textbox(r, text, fontname=font, fontsize=size, align=align, lineheight=1.35)
        return y + (h - rest) + 4 if rest >= 0 else y + h

    y = box(104, d.get("ip_name") or "", 12, "b", 1, 30)
    y = box(y, "Школа английского языка One English", 11, "r", 1, 30)
    y = box(y, "г. Шымкент" + (f", {d['address']}" if d.get("address") else "") + (f", тел. {d['phone']}" if d.get("phone") else ""), 11, "r", 1, 40)
    page.draw_line((M, y + 2), (W - M, y + 2), color=(0.0, 0.13, 0.41), width=1.2)
    y = box(y + 14, f"Исх. № {d.get('number') or '________'} от {d.get('date') or '«___» ________ 20__ г.'}", 12, "r", 0, 30)
    y = box(y + 26, "СПРАВКА", 16, "b", 1, 40)
    who = "она" if d.get("gender") == "f" else "он"
    birth = f", дата рождения {d['birth']}," if d.get("birth") else ""
    body = (f"Дана {d.get('full_name', '')}{birth} в том, что {who} действительно обучается английскому языку в школе One English, "
            f"филиал «{d.get('branch', '')}», с {d.get('start') or '________'} по настоящее время.")
    y = box(y + 10, "        " + body, 12.5, "r", 3, 160)
    rows = [("Уровень", d.get("level")), ("Группа", d.get("groups")), ("Дни и время занятий", d.get("schedule")),
            ("Форма обучения", d.get("form"))]
    y += 8
    for label, value in rows:
        if value:
            y = box(y, f"{label}: {value}", 12.5, "r", 0, 60)
    y = box(y + 12, f"Справка дана для предъявления {d.get('purpose') or DEFAULT_PURPOSE}.", 12.5, "r", 0, 60)
    y = max(y + 50, 560)
    page.insert_text((M, y), "Руководитель", fontname="r", fontsize=12.5)
    page.draw_line((M + 92, y + 2), (M + 262, y + 2), color=(0, 0, 0), width=0.6)
    page.insert_text((M + 272, y), d.get("director") or "", fontname="r", fontsize=12.5)
    page.insert_text((M + 40, y + 46), "М.П.", fontname="r", fontsize=12.5)
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out
