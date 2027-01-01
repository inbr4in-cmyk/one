"""SMM content plan (owner, 15.12.2026): the SMM loads each week from the same Excel file («Контент-план DD.MM–DD.MM»),
the programme shows it by day and the team marks the fact: ready, published (with a link), missed. Sheet «План» only;
row 1 holds the column names. Loading a week again replaces that week; the fact of a line with the same day and code stays.
"""

import io
import re
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import delete, func, or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, not_found
from app.core.schemas import In
from app.models import ContentPlanItem, User
from app.services.clock import now, today

router = APIRouter(tags=["content-plan"])

COLUMNS = {  # name in the file -> field
    "дата": "day", "время": "time_text", "аккаунт": "account", "формат": "format", "количество": "qty", "код": "code",
    "тема": "topic", "соавтор": "coauthor", "рубрика": "rubric", "язык": "lang", "кодовое слово": "code_word",
    "сценарий и подпись": "script", "ответственный": "responsible",
}
REQUIRED = ("day", "format", "code", "topic")
HEAD = ["Дата", "Время", "Аккаунт", "Формат", "Количество", "Код", "Тема", "Соавтор", "Рубрика", "Язык", "Кодовое слово",
        "Сценарий и подпись", "Ответственный"]
LIMITS = {"time_text": 32, "account": 120, "format": 64, "code": 64, "coauthor": 255, "rubric": 120, "lang": 16,
          "code_word": 120, "responsible": 120, "topic": 2000, "script": 20000}
STATUSES = ("planned", "ready", "published", "missed")
MAX_FILE = 2 * 1024 * 1024
TODO = re.compile(r"\[[^\]]*\]")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _day(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*", v) or None
        if m:
            try:
                return date(int(m[3]), int(m[2]), int(m[1]))
            except ValueError:
                return None
        try:
            return date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, datetime):
        return v.strftime("%H:%M") if v.date() == date(1899, 12, 30) or v.year < 1901 else v.strftime("%d.%m.%Y")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s or None


def parse_xlsx(raw: bytes) -> tuple[list[dict], list[str]]:
    """Rows of sheet «План» (else the first sheet). Errors name the row as Excel shows it."""
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 — anything that is not a readable .xlsx
        return [], ["Это не файл Excel (.xlsx)"]
    ws = wb["План"] if "План" in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = next(rows, None) or ()
    cols = {i: COLUMNS[str(h).strip().lower()] for i, h in enumerate(head) if h is not None and str(h).strip().lower() in COLUMNS}
    missing = [h for h in HEAD if COLUMNS[h.lower()] in REQUIRED and COLUMNS[h.lower()] not in cols.values()]
    if missing:
        return [], [f"В первой строке нет столбцов: {', '.join(missing)}"]
    out, errors = [], []
    for n, r in enumerate(rows, start=2):
        if n > 1002:
            errors.append("Больше 1000 строк")
            break
        vals = {f: r[i] if i < len(r) else None for i, f in cols.items()}
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in vals.values()):
            continue
        item = {"row": n, "day": _day(vals.get("day"))}
        for f in COLUMNS.values():
            if f not in ("day", "qty"):
                item[f] = _text(vals.get(f))
                if item[f] and len(item[f]) > LIMITS[f]:
                    item[f] = item[f][:LIMITS[f]]
        q = vals.get("qty")
        try:
            item["qty"] = 1 if q is None or (isinstance(q, str) and not q.strip()) else int(float(q))
        except (TypeError, ValueError):
            item["qty"] = None
        bad = [name for name, f in (("Дата", "day"), ("Формат", "format"), ("Код", "code"), ("Тема", "topic")) if not item[f]]
        if bad:
            errors.append(f"Строка {n}: не заполнено {', '.join(bad)}")
        elif item["qty"] is None or not 0 < item["qty"] <= 100:
            errors.append(f"Строка {n}: «Количество» должно быть числом от 1 до 100")
        else:
            out.append(item)
        if len(errors) > 50:
            break
    seen: dict[tuple, int] = {}
    for it in out:
        k = (monday(it["day"]), it["code"].lower())
        if k in seen:
            errors.append(f"Строка {it['row']}: код «{it['code']}» уже есть в этой неделе (строка {seen[k]})")
        seen.setdefault(k, it["row"])
    return out, errors


def _out(i: ContentPlanItem, names: dict[int, str]) -> dict:
    return {
        "id": i.id, "day": i.day.isoformat(), "time": i.time_text, "account": i.account, "format": i.format, "qty": i.qty,
        "code": i.code, "topic": i.topic, "coauthor": i.coauthor, "rubric": i.rubric, "lang": i.lang, "code_word": i.code_word,
        "script": i.script, "responsible": i.responsible, "status": i.status, "done_qty": i.done_qty, "link": i.link, "note": i.note,
        "marked_by": names.get(i.marked_by) if i.marked_by else None, "marked_at": i.marked_at.isoformat() if i.marked_at else None,
        "todo": bool(TODO.search(i.topic or "") or TODO.search(i.script or "")),
        "late": i.status in ("planned", "ready") and i.day < today(),
    }


@router.get("/content-plan")
async def week(db: DB, week: date | None = None, actor: Actor = require("content", "view")) -> dict:
    start = monday(week or today())
    rows = list(await db.scalars(select(ContentPlanItem).where(ContentPlanItem.week_start == start)
                                 .order_by(ContentPlanItem.day, ContentPlanItem.position, ContentPlanItem.id)))
    ids = {r.marked_by for r in rows if r.marked_by}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}
    summary: dict[str, dict] = {}
    for r in rows:
        s = summary.setdefault(r.format, {"format": r.format, "plan": 0, "done": 0, "days": {}})
        got = (r.done_qty if r.done_qty is not None else r.qty) if r.status == "published" else 0
        s["plan"] += r.qty
        s["done"] += got
        d = s["days"].setdefault(r.day.isoformat(), {"plan": 0, "done": 0})
        d["plan"] += r.qty
        d["done"] += got
    weeks = [w.isoformat() for w in await db.scalars(
        select(ContentPlanItem.week_start).group_by(ContentPlanItem.week_start).order_by(ContentPlanItem.week_start.desc()).limit(60))]
    return {"week_start": start.isoformat(), "week_end": (start + timedelta(days=6)).isoformat(),
            "items": [_out(r, names) for r in rows], "summary": list(summary.values()), "weeks": weeks,
            "can_edit": actor.can("content", "edit")}


@router.get("/content-plan/items")
async def items(db: DB, date_from: date, date_to: date, status: str | None = None, account: str | None = None,
                format: str | None = None, actor: Actor = require("content", "view")) -> dict:
    """Content plan items between two dates (up to 93 days), with filters by status, account and format; plan and fact
    per format. status: planned (в плане), ready (готово), published (вышло), missed (не вышло), late (просрочено)."""
    if date_to < date_from or (date_to - date_from).days > 92:
        raise bad_request("Период: с какого по какое число, не больше 93 дней")
    q = select(ContentPlanItem).where(ContentPlanItem.day >= date_from, ContentPlanItem.day <= date_to)
    if status == "late":
        q = q.where(ContentPlanItem.status.in_(("planned", "ready")), ContentPlanItem.day < today())
    elif status:
        if status not in STATUSES:
            raise bad_request("Статус: planned, ready, published, missed или late")
        q = q.where(ContentPlanItem.status == status)
    if account:
        q = q.where(ContentPlanItem.account.ilike(f"%{account.strip()[:60]}%"))
    if format:
        q = q.where(ContentPlanItem.format.ilike(f"%{format.strip()[:60]}%"))
    rows = list(await db.scalars(q.order_by(ContentPlanItem.day, ContentPlanItem.position, ContentPlanItem.id).limit(1000)))
    ids = {r.marked_by for r in rows if r.marked_by}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}
    summary: dict[str, dict] = {}
    for r in rows:
        x = summary.setdefault(r.format, {"format": r.format, "plan": 0, "done": 0, "missed": 0})
        x["plan"] += r.qty
        x["done"] += (r.done_qty if r.done_qty is not None else r.qty) if r.status == "published" else 0
        x["missed"] += r.qty if r.status == "missed" else 0
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), "count": len(rows),
            "items": [_out(r, names) for r in rows], "summary": list(summary.values())}


@router.post("/content-plan/import")
async def import_plan(db: DB, file: UploadFile = File(...), commit: bool = False, actor: Actor = require("content", "edit")) -> dict:
    """First a preview (weeks, lines, what is wrong); `commit=true` replaces those weeks."""
    raw = await file.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise bad_request("Файл больше 2 МБ")
    items, errors = parse_xlsx(raw)
    weeks = sorted({monday(i["day"]) for i in items})
    if len(weeks) > 6:
        errors.append("В файле больше 6 недель: загрузите по одной неделе")
    old = {}
    if weeks:
        old = {(o.week_start, o.day, o.code.lower()): o for o in await db.scalars(
            select(ContentPlanItem).where(ContentPlanItem.week_start.in_(weeks)))}
    replaced = sum(1 for k in old)
    out = {"rows": len(items), "weeks": [w.isoformat() for w in weeks], "replaced": replaced, "errors": errors[:50],
           "saved": False}
    if not commit or errors or not items:
        return out
    await db.execute(delete(ContentPlanItem).where(ContentPlanItem.week_start.in_(weeks)))
    for pos, it in enumerate(items):
        w = monday(it["day"])
        prev = old.get((w, it["day"], it["code"].lower()))
        row = ContentPlanItem(week_start=w, position=pos, uploaded_by=actor.id,
                              **{k: v for k, v in it.items() if k != "row"})
        if prev is not None:  # the same line loaded again keeps what was marked
            row.status, row.done_qty, row.link, row.note = prev.status, prev.done_qty, prev.link, prev.note
            row.marked_by, row.marked_at = prev.marked_by, prev.marked_at
        db.add(row)
    await write_audit(db, actor_id=actor.id, action="content.import", entity="content_plan", ip=actor.ip,
                      after={"weeks": out["weeks"], "rows": len(items)}, note=(file.filename or "")[:120])
    await db.commit()
    out["saved"] = True
    return out


class MarkIn(In):
    status: str = Field(pattern="^(planned|ready|published|missed)$")
    done_qty: int | None = Field(default=None, ge=0, le=100)
    link: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=500)


LINK_KIND = (("reels", r"instagram\.com/(reels?|p)/"), ("карусел", r"instagram\.com/p/"), ("пост", r"instagram\.com/p/"),
             ("сторис", r"instagram\.com/stories/"), ("эфир", r"instagram\.com/"))


def planned_at(it: ContentPlanItem) -> datetime:
    from app.services.clock import at_local

    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})", it.time_text or "")
    hm = time(int(m[1]), int(m[2])) if m and int(m[1]) < 24 and int(m[2]) < 60 else time(0, 0)
    return at_local(it.day, hm)


def _check_mark(it: ContentPlanItem, status: str, link: str | None, qty: int | None, note: str) -> None:
    """ТЗ SMM v5 (owner 17.12.2026): «вышло» not before the planned time, with a link of the right format, stories with
    their number; «не вышло» with the reason. Filming and the videographer's videos need no link."""
    if status == "missed" and not note:
        raise bad_request("Укажите причину, почему не вышло")
    if status != "published":
        return
    if now() < planned_at(it):
        raise bad_request(f"Ещё рано: по плану {it.day:%d.%m} {it.time_text or ''}".strip())
    if _shoot(it.format):
        return
    fmt = it.format.lower()
    if "сторис" in fmt and not qty:
        raise bad_request("Укажите, сколько сторис вышло")
    if not link:
        raise bad_request("Для «Вышло» нужна ссылка на публикацию")
    if "tiktok" in (it.account or "").lower():
        if "tiktok.com/" not in link:
            raise bad_request("Нужна ссылка на TikTok")
        return
    for word, rx in LINK_KIND:
        if word in fmt and not re.search(rx, link):
            raise bad_request(f"Ссылка не подходит к формату «{it.format}»")
    if "instagram.com/" not in link:
        raise bad_request("Нужна ссылка на Instagram")


@router.patch("/content-plan/items/{item_id}")
async def mark(item_id: int, body: MarkIn, db: DB, actor: Actor = require("content", "edit")) -> dict:
    it = await db.get(ContentPlanItem, item_id)
    if it is None:
        raise not_found("Пункт плана")
    link = (body.link or "").strip() or None
    if link and not re.match(r"^https://[^\s]+$", link):
        raise bad_request("Ссылка должна начинаться с https://")
    _check_mark(it, body.status, link, body.done_qty, (body.note or "").strip())
    it.status, it.link, it.note = body.status, link, (body.note or "").strip() or None
    it.done_qty = body.done_qty if body.status == "published" else None
    it.marked_by, it.marked_at = actor.id, now()
    await write_audit(db, actor_id=actor.id, action="content.mark", entity="content_plan", entity_id=it.id, ip=actor.ip,
                      after={"status": it.status, "done_qty": it.done_qty})
    await db.commit()
    return _out(it, {actor.id: actor.user.full_name})


@router.get("/content-plan/template")
async def template(actor: Actor = require("content", "view")) -> Response:
    """An empty file with the right columns and the «Как заполнять» sheet."""
    import openpyxl
    from openpyxl.styles import Alignment, Font

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "План"
    ws.append(HEAD)
    for c in ws[1]:
        c.font = Font(bold=True)
    start = monday(today()) + timedelta(days=7)
    ws.append([start.strftime("%d.%m.%Y"), "весь день", "@1eng.kz", "Сторис", 5, "С-1", "Тема сторис дня", None, "Сторис дня", "RU",
               None, "09:00 — …", "SMM"])
    ws.append([start.strftime("%d.%m.%Y"), "17:40", "@1eng.kz", "Reels", 1, "R1", "Тема ролика", None, "Тренд", "RU", "ПРОБНЫЙ",
               "Хук, кадры, подпись", "SMM"])
    for col, w in zip("ABCDEFGHIJKLM", (12, 11, 12, 14, 11, 10, 40, 16, 16, 7, 15, 60, 14), strict=True):
        ws.column_dimensions[col].width = w
    help_ = wb.create_sheet("Как заполнять")
    for line in (
        "Редактируйте только лист «План»; названия столбцов в первой строке не меняйте.",
        "Одна строка — один пункт плана.",
        "Обязательные столбцы: Дата, Формат, Код, Тема. У съёмки и видео от видеографа аккаунт пустой.",
        "Дата — в виде 14.12.2026. Время — в виде 17:40. У сторис пишется «весь день».",
        "Сторис — одна строка на день, в «Количество» — сколько сторис должно выйти за день.",
        "Код не повторяется в пределах недели.",
        "Факт и статус в файл не вносятся: их отмечают в программе.",
        "Квадратные скобки [ ] — то, что ещё нужно уточнить.",
    ):
        help_.append([line])
    help_.column_dimensions["A"].width = 110
    for r in help_.iter_rows():
        r[0].alignment = Alignment(wrap_text=True)
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=content-plan-template.xlsx"})



# ---------- evening check (ТЗ v5, п. 9, owner 17.12.2026) ----------
SHOOT = ("съёмка", "съемка", "видео от видеографа")


def _shoot(fmt: str) -> bool:
    return any(fmt.lower().startswith(s) for s in SHOOT)


async def _people(db, words: tuple[str, ...]) -> list[int]:
    from app.models.identity import Role, UserRole

    return list(await db.scalars(
        select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
        .where(or_(*[func.lower(Role.name).contains(w) for w in words], Role.code.in_(words)), Role.archived_at.is_(None), User.is_active.is_(True),
               User.archived_at.is_(None), User.kind == "staff").distinct().order_by(User.id)))


async def evening_check(db, day: date | None = None) -> dict:
    """Mon–Sat at 20:00: one task for the SMM listing today's lines with no «вышло» / «не вышло» (due 23:00);
    the same for the videographer about «Съёмка» / «Видео от видеографа». Nothing open → no task."""
    from app.models import Task, TaskAssignee
    from app.models.work import TaskStatus
    from app.services.clock import at_local
    from app.services.messaging import notify_user

    d = day or today()
    if d.weekday() == 6:
        return {"skipped": "sunday"}
    rows = list(await db.scalars(select(ContentPlanItem).where(ContentPlanItem.day == d,
                                                               ContentPlanItem.status.in_(("planned", "ready")))
                                 .order_by(ContentPlanItem.time_text.nulls_last(), ContentPlanItem.position)))
    out: dict = {}
    from app.models.identity import Role, UserRole

    owner = await db.scalar(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "owner")
                            .order_by(UserRole.user_id).limit(1))
    for who, word, items in (("smm", ("smm", "смм"), [r for r in rows if not _shoot(r.format)]),
                             ("video", ("видеограф",), [r for r in rows if _shoot(r.format)])):
        if not items:
            out[who] = 0
            continue
        people = await _people(db, word)
        if not people:
            out[who] = "нет сотрудника"
            continue
        lines = [f"• {r.code} · {r.format}{' ×' + str(r.qty) if r.qty > 1 else ''} · {r.time_text or '—'} · {r.topic[:120]}" for r in items]
        t = Task(title=f"Контент-план {d:%d.%m}: отметьте {len(items)} пункт(ов)",
                 description="Отметьте каждый пункт: «вышло» со ссылкой или «не вышло» с причиной.\n" + "\n".join(lines),
                 creator_id=owner or people[0], due_at=at_local(d, time(23, 0)), status=TaskStatus.NEW,
                 auto_kind="content", link_type="content", extra={"day": d.isoformat(), "items": [r.id for r in items]})
        db.add(t)
        await db.flush()
        for uid in people:
            db.add(TaskAssignee(task_id=t.id, user_id=uid))
            await notify_user(db, uid, "task", t.title, link=f"/tasks/{t.id}")
        out[who] = len(items)
    await db.commit()
    return out
