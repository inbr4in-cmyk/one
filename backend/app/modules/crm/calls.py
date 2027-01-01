"""Calls of the Binotel telephony on the site (owner, 30.11.2026): incoming (answered or missed) and outgoing."""
from datetime import date, timedelta

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import aliased

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, not_found
from app.core.query import paginate
from app.core.security import mask_phone
from app.models import Lead, LeadEvent, PhoneCall, Student
from app.services import binotel
from app.services.clock import local_range, today

router = APIRouter(prefix="/crm", tags=["crm"])
_later = aliased(PhoneCall)
# A missed call is answered for when the client got through later, or a manager wrote down a call with the lead after it.
CALLED_BACK = exists().where(_later.phone == PhoneCall.phone, _later.answered.is_(True), _later.started_at > PhoneCall.started_at) | exists().where(
    LeadEvent.lead_id == PhoneCall.lead_id, LeadEvent.kind == "call", LeadEvent.actor_id.is_not(None), LeadEvent.at > PhoneCall.started_at)
WAITING = and_(PhoneCall.incoming.is_(True), PhoneCall.answered.is_(False), PhoneCall.phone != "", ~CALLED_BACK)


def status(c: PhoneCall) -> str:
    if not c.incoming:
        return "out" if c.answered else "out_missed"
    if c.disposition.startswith("VM"):
        return "voicemail"
    return "answered" if c.answered else "busy" if c.disposition == "BUSY" else "missed"


@router.get("/calls")
async def calls(db: DB, actor: Actor = require("crm", "view"), date_from: date | None = None, date_to: date | None = None,
                kind: str = Query("all", pattern="^(all|missed|answered|waiting|outgoing)$"), q: str | None = Query(None, max_length=32),
                limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> dict:
    d1 = date_to or today()
    d0 = min(date_from or d1 - timedelta(days=6), d1)
    start, end = local_range(d0, d1)
    period = [PhoneCall.started_at >= start, PhoneCall.started_at < end]
    digits = "".join(ch for ch in (q or "") if ch.isdigit())
    if digits:
        period.append(PhoneCall.phone.contains(digits[-10:] if len(digits) >= 10 else digits))
    inc = PhoneCall.incoming.is_(True)
    total, answered, missed, waiting, outgoing = (await db.execute(select(
        func.count(), func.count().filter(inc, PhoneCall.answered.is_(True)), func.count().filter(inc, PhoneCall.answered.is_(False)),
        func.count().filter(WAITING), func.count().filter(~inc)).where(*period))).one()
    query = select(PhoneCall).where(*period)
    if kind == "waiting":
        query = query.where(WAITING)
    elif kind == "outgoing":
        query = query.where(~inc)
    elif kind != "all":
        query = query.where(inc, PhoneCall.answered.is_(kind == "answered"))
    open_ids = set(await db.scalars(select(PhoneCall.id).where(*period, WAITING)))
    rows, n = await paginate(db, query.order_by(PhoneCall.started_at.desc(), PhoneCall.id.desc()), limit, offset)
    leads = dict((await db.execute(select(Lead.id, Lead.full_name).where(Lead.id.in_({c.lead_id for c in rows if c.lead_id} or {0})))).all())
    students = dict((await db.execute(select(Student.id, Student.full_name).where(Student.id.in_({c.student_id for c in rows if c.student_id} or {0})))).all())
    known = await binotel.names(db)
    full = actor.can("students", "view_contacts") or actor.can("crm", "edit")  # the same rule as a lead's phone
    return {
        "date_from": d0, "date_to": d1, "total": n, "limit": limit, "offset": offset,
        "stats": {"all": total, "answered": answered, "missed": missed, "waiting": waiting, "outgoing": outgoing},
        "items": [{
            "id": c.id, "started_at": c.started_at, "incoming": c.incoming, "answered": c.answered, "status": status(c),
            # a missed call: has anybody reached the client since
            "has_record": bool(c.answered and c.billsec) and actor.can("calls", "listen"),  # owner 18.12.2026
            "called_back": None if c.answered or not c.incoming or not c.phone else c.id not in open_ids, "waitsec": c.waitsec, "billsec": c.billsec,
            "phone": (c.phone if full else mask_phone(c.phone)) or None,
            "employee": binotel.who(known, c.employee, c.internal), "internal": c.internal, "line": c.line,
            "lead": {"id": c.lead_id, "name": leads.get(c.lead_id)} if c.lead_id else None,
            "student": {"id": c.student_id, "name": students.get(c.student_id)} if c.student_id else None,
        } for c in rows],
    }


@router.get("/calls/record")
async def call_record(db: DB, actor: Actor = require("calls", "listen"), call_id: int | None = None,
                      ext: str | None = Query(None, max_length=64)) -> Response:
    """Listen to a call (owner, 17.12.2026): from the list of calls (call_id) or a lead's history (ext = Binotel id)."""
    c = await db.get(PhoneCall, call_id) if call_id else await db.scalar(select(PhoneCall).where(PhoneCall.external_id == ext)) if ext else None
    if c is None:
        raise not_found("Звонок")
    if not c.answered or not c.billsec:
        raise bad_request("У этого звонка нет разговора")
    if not binotel.ready():
        raise bad_request("Binotel не подключён")
    try:
        audio, kind = await binotel.record(c.external_id)
    except RuntimeError as e:
        raise bad_request(str(e)) from None
    await write_audit(db, actor_id=actor.id, action="call.listen", entity="phone_call", entity_id=c.id, ip=actor.ip)
    await db.commit()
    return Response(audio, media_type=kind, headers={"Cache-Control": "no-store", "Content-Disposition": "inline"})
