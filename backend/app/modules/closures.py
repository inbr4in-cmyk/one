"""«Школа не работает» and mass lesson cancelling (owner's ТЗ 01.01.2027)."""

from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, not_found
from app.core.schemas import In
from app.models import Branch, SchoolClosure, User
from app.services import closures as cl

router = APIRouter(tags=["schedule"])
MAX_DAYS = 62


def _check(d1: date, d2: date) -> None:
    if d2 < d1:
        raise bad_request("Дата «по» раньше даты «с»")
    if (d2 - d1).days >= MAX_DAYS:
        raise bad_request(f"Не больше {MAX_DAYS} дней за раз")


def _branch(actor: Actor, branch_id: int | None) -> set[int] | None:
    allowed = actor.branches_for("schedule", "closures")
    if allowed is not None:
        if not branch_id:
            raise bad_request("Выберите филиал: всю школу отмечает владелец")
        actor.ensure_branch("schedule", "closures", branch_id)
    return allowed


async def _out(db: DB, items: list[SchoolClosure]) -> list[dict]:
    names = dict((await db.execute(select(Branch.id, Branch.name))).all())
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({c.created_by for c in items} or {0})))).all())
    return [{"id": c.id, "kind": c.kind, "kind_name": cl.KINDS.get(c.kind, c.kind), "reason": c.reason, "label": cl.label(c),
             "date_from": c.date_from, "date_to": c.date_to, "branch_id": c.branch_id, "branch": names.get(c.branch_id) if c.branch_id else None,
             "lessons": c.lessons, "by": users.get(c.created_by), "at": c.created_at} for c in items]


@router.get("/closures")
async def list_closures(db: DB, date_from: date, date_to: date, branch_id: int | None = None,
                        actor: Actor = require("schedule", "view")) -> dict:
    """Closed days of the period, for the date strip of the schedule and attendance."""
    allowed = actor.branches_for("schedule", "view")
    branches = {branch_id} if branch_id else allowed
    items = await cl.active(db, date_from, min(date_to, date_from + timedelta(days=400)), branches)
    return {"items": await _out(db, items), "can_edit": actor.can("schedule", "closures"),
            "whole_school": actor.can("schedule", "closures") and actor.branches_for("schedule", "closures") is None}


class RangeIn(In):
    date_from: date
    date_to: date
    branch_id: int | None = None


class ClosureIn(RangeIn):
    kind: str = Field(pattern="^(weekend|holiday|vacation)$")
    reason: str = Field(min_length=3, max_length=255)


@router.post("/closures/preview")
async def closure_preview(body: RangeIn, db: DB, actor: Actor = require("schedule", "closures")) -> dict:
    _check(body.date_from, body.date_to)
    _branch(actor, body.branch_id)
    return await cl.preview(db, body.date_from, body.date_to, body.branch_id)


@router.post("/closures", status_code=201)
async def create_closure(body: ClosureIn, db: DB, actor: Actor = require("schedule", "closures")) -> dict:
    _check(body.date_from, body.date_to)
    _branch(actor, body.branch_id)
    if body.branch_id and await db.get(Branch, body.branch_id) is None:
        raise not_found("Филиал")
    c = SchoolClosure(kind=body.kind, reason=body.reason.strip(), date_from=body.date_from, date_to=body.date_to,
                      branch_id=body.branch_id, created_by=actor.id)
    db.add(c)
    await db.flush()
    n = await cl.apply(db, c)
    await write_audit(db, actor_id=actor.id, action="closure.create", entity="school_closure", entity_id=c.id, branch_id=c.branch_id,
                      ip=actor.ip, after={"kind": c.kind, "reason": c.reason, "date_from": c.date_from.isoformat(),
                                          "date_to": c.date_to.isoformat(), "branch_id": c.branch_id, "lessons": n})
    await db.commit()
    return (await _out(db, [c]))[0]


@router.delete("/closures/{cid}")
async def remove_closure(cid: int, db: DB, actor: Actor = require("schedule", "closures")) -> dict:
    c = await db.get(SchoolClosure, cid)
    if c is None or c.removed_at is not None:
        raise not_found("Отметка")
    allowed = actor.branches_for("schedule", "closures")
    if allowed is not None and c.branch_id not in allowed:
        raise bad_request("Эту отметку снимает владелец")
    back, busy = await cl.lift(db, c, actor.id)
    await write_audit(db, actor_id=actor.id, action="closure.remove", entity="school_closure", entity_id=c.id, branch_id=c.branch_id,
                      ip=actor.ip, before={"kind": c.kind, "reason": c.reason, "date_from": c.date_from.isoformat(),
                                           "date_to": c.date_to.isoformat(), "branch_id": c.branch_id},
                      after={"lessons_back": back, "lessons_busy": busy})
    await db.commit()
    return {"lessons_back": back, "lessons_busy": busy}


class BulkIn(RangeIn):
    teacher_id: int | None = None
    group_id: int | None = None
    reason: str | None = Field(default=None, max_length=255)


@router.post("/lessons/bulk-cancel")
async def bulk_cancel(body: BulkIn, db: DB, preview: bool = False, actor: Actor = require("schedule", "closures")) -> dict:
    """Mass cancelling apart from days off: the lessons of a date or period, of a branch, a teacher or a group, with one reason."""
    from app.modules.academics.router import do_cancel

    _check(body.date_from, body.date_to)
    allowed = actor.branches_for("schedule", "closures")
    if body.branch_id:
        actor.ensure_branch("schedule", "closures", body.branch_id)
    if preview:
        return await cl.preview(db, body.date_from, body.date_to, body.branch_id, allowed, body.teacher_id, body.group_id)
    reason = (body.reason or "").strip()
    if len(reason) < 3:
        raise bad_request("Укажите причину отмены")
    lessons = list(await db.scalars(cl._lessons(body.date_from, body.date_to, body.branch_id, allowed, body.teacher_id, body.group_id)))
    for x in lessons:
        await do_cancel(db, x, reason, actor.id, actor.ip)
    await write_audit(db, actor_id=actor.id, action="lesson.bulk_cancel", entity="lesson", entity_id=None, branch_id=body.branch_id,
                      ip=actor.ip, after={"date_from": body.date_from.isoformat(), "date_to": body.date_to.isoformat(),
                                          "branch_id": body.branch_id, "teacher_id": body.teacher_id, "group_id": body.group_id,
                                          "reason": reason, "lessons": len(lessons)})
    await db.commit()
    return {"cancelled": len(lessons)}
