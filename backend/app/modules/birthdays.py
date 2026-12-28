"""«Поздравления» (owner's ТЗ 26.12.2026): today's greetings with ready WhatsApp texts, upcoming birthdays, the log,
the cards without a birth date and the owner's settings. A manager sees the greetings given to him, a branch admin his
branch, the owner everything."""
from datetime import date, timedelta

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, forbidden, not_found
from app.core.schemas import In
from app.models import BirthdayCase, Branch, Student, User
from app.services import birthdays as bd
from app.services.clock import local, now

router = APIRouter(prefix="/birthdays", tags=["birthdays"])
FAILS = ("нет WhatsApp", "неверный номер", "другое")


def _admin(actor: Actor) -> bool:
    return actor.is_owner or "branch_admin" in actor.role_codes


def _scope(actor: Actor, stmt):
    if actor.is_owner:
        return stmt
    if "branch_admin" in actor.role_codes:
        return stmt.where(or_(BirthdayCase.branch_id.in_(actor.branch_ids or {0}), BirthdayCase.assignee_id == actor.id))
    return stmt.where(BirthdayCase.assignee_id == actor.id)


async def _out(db: DB, cases: list[BirthdayCase]) -> list[dict]:
    names = {}
    ids = {c.assignee_id for c in cases if c.assignee_id}
    if ids:
        names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all())
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    return [{"id": c.id, "kind": c.kind, "ref_id": c.ref_id, "day": c.day, "group": c.group, "name": c.name, "late": c.late,
             "status": c.status, "branch": branches.get(c.branch_id), "assignee": names.get(c.assignee_id), "task_id": c.task_id,
             "discount_until": c.discount_until, "recipients": c.recipients or [], "chats": c.chats or []} for c in cases]


@router.get("")
async def list_cases(db: DB, actor: Actor = require_staff(), date_from: date | None = None, date_to: date | None = None,
                     status: str | None = Query(None, pattern="^(open|done|skipped)$"), case: int | None = None) -> dict:
    d = local(now()).date()
    stmt = _scope(actor, select(BirthdayCase))
    if case:
        stmt = stmt.where(BirthdayCase.id == case)
    else:
        stmt = stmt.where(BirthdayCase.day >= (date_from or d - timedelta(days=1)), BirthdayCase.day <= (date_to or d))
    if status:
        stmt = stmt.where(BirthdayCase.status == status)
    cases = list(await db.scalars(stmt.order_by(BirthdayCase.day.desc(), BirthdayCase.id).limit(500)))
    return {"items": await _out(db, cases), "fails": FAILS}


class MarkIn(In):
    key: str = Field(max_length=32)
    sent: bool
    fail: str | None = Field(default=None, max_length=40)


@router.post("/{case_id}/mark")
async def mark(case_id: int, body: MarkIn, db: DB, actor: Actor = require_staff()) -> dict:
    case = await db.scalar(_scope(actor, select(BirthdayCase).where(BirthdayCase.id == case_id)))
    if case is None:
        raise not_found()
    if not body.sent and body.fail not in FAILS:
        raise bad_request("Укажите причину")
    try:
        await bd.mark(db, case, body.key, body.sent, body.fail, actor.id, now())
    except ValueError as e:
        raise bad_request(str(e)) from e
    await db.commit()
    return (await _out(db, [case]))[0]


@router.get("/upcoming")
async def upcoming(db: DB, actor: Actor = require_staff(), days: int = Query(30, ge=1, le=60)) -> dict:
    if not _admin(actor) and "office_manager" not in actor.role_codes:
        raise forbidden()
    d = local(now()).date()
    out = []
    for i in range(days + 1):
        day = d + timedelta(days=i)
        students, leads = await bd._people_on(db, day)
        for s in students:
            if s.status in bd.CURRENT + bd.FORMER and (actor.is_owner or s.branch_id in actor.branch_ids):
                out.append({"day": day, "kind": "student", "id": s.id, "name": s.full_name, "group": "current" if s.status in bd.CURRENT else "former",
                            "age": bd.age_on(s.birth_date, day)})
        for x in leads:
            if actor.is_owner or x.branch_id is None or x.branch_id in actor.branch_ids:
                out.append({"day": day, "kind": "lead", "id": x.id, "name": x.child_name or x.full_name, "group": "lead",
                            "age": bd.age_on(x.birth_date, day)})
    return {"items": out[:1000]}


@router.get("/missing")
async def missing(db: DB, actor: Actor = require_staff()) -> dict:
    """Current students without a birth date: the office fills them in."""
    if not _admin(actor) and "office_manager" not in actor.role_codes:
        raise forbidden()
    stmt = select(Student.id, Student.full_name, Student.branch_id).where(
        Student.archived_at.is_(None), Student.birth_date.is_(None), Student.status.in_(bd.CURRENT))
    if not actor.is_owner:
        stmt = stmt.where(Student.branch_id.in_(actor.branch_ids or {0}))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (await db.execute(stmt.order_by(Student.full_name).limit(300))).all()
    return {"total": total, "items": [{"id": i, "name": n, "branch_id": b} for i, n, b in rows]}


@router.get("/settings")
async def get_settings_(db: DB, actor: Actor = require_staff()) -> dict:
    if not _admin(actor):
        raise forbidden()
    return {"settings": await bd.config(db), "defaults": bd.DEFAULT_TEXTS, "can_edit": actor.is_owner}


class SettingsIn(In):
    enabled: bool = False
    branch_ids: list[int] = Field(default_factory=list, max_length=20)
    chats_current: bool = True
    task_current: bool = True
    task_former: bool = True
    task_lead: bool = True
    chat_time: str = Field("10:00", pattern=r"^\d{2}:\d{2}$")
    task_time: str = Field("09:00", pattern=r"^\d{2}:\d{2}$")
    due_time: str = Field("12:00", pattern=r"^\d{2}:\d{2}$")
    discount_pct: int = Field(10, ge=0, le=100)
    discount_days: int = Field(14, ge=1, le=60)
    texts: dict[str, dict[str, str]] = Field(default_factory=dict)


@router.put("/settings")
async def put_settings(body: SettingsIn, db: DB, actor: Actor = require_staff()) -> dict:
    if not actor.is_owner:
        raise forbidden()
    allowed = {k + s for k in bd.KINDS for s in ("", "_late")}
    texts = {k: {lg: (v.get(lg) or "").strip()[:1000] for lg in ("ru", "kk") if (v.get(lg) or "").strip()}
             for k, v in body.texts.items() if k in allowed}
    cfg = await bd.save(db, {**body.model_dump(), "texts": {k: v for k, v in texts.items() if v}})
    await write_audit(db, actor_id=actor.id, action="birthdays.settings", entity="setting", ip=actor.ip,
                      after={"enabled": cfg["enabled"], "branch_ids": cfg["branch_ids"]})
    await db.commit()
    return {"settings": cfg}


class TestIn(In):
    kind: str = Field(pattern="^(student|parent|gift_adult|gift_parent)$")
    lang: str = Field("ru", pattern="^(ru|kk)$")
    late: bool = False


@router.post("/settings/test")
async def test_send(body: TestIn, db: DB, actor: Actor = require_staff()) -> dict:
    """The owner sees a greeting in his own chat «One English — уведомления» before switching on."""
    if not actor.is_owner:
        raise forbidden()
    from app.services.chats import school_notice
    cfg = await bd.config(db)
    d = local(now()).date()
    text = bd.text_for(cfg, body.kind, body.lang, bd.first_name(actor.user.full_name) or actor.user.full_name, d + timedelta(days=int(cfg["discount_days"])), body.late)
    await school_notice(db, actor.id, text, None)
    await db.commit()
    return {"text": text}


@router.get("/discount")
async def discount(db: DB, kind: str = Query(pattern="^(student|lead)$"), ref_id: int = Query(ge=1), actor: Actor = require_staff()) -> dict:
    return {"until": await bd.discount(db, kind, ref_id, local(now()).date())}
