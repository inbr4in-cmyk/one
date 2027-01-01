"""«Недожатые» and the touch settings (owner's ТЗ «что взять из Xrox», 26.12.2026). A manager sees his own leads, a branch
admin his branch, the owner everyone: the same scope as the CRM board."""
import re
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, forbidden
from app.core.query import icontains
from app.core.schemas import In
from app.core.security import mask_phone
from app.core.permissions import OWN
from app.models import Branch, Conversation, ExternalMessage, Lead, LeadEvent, LeadStage, PhoneCall, Task, User
from app.modules.crm.service import lead_filter
from app.modules.crm.tasks import LEAD_TASK, OPEN, _make, _sync
from app.services import touches
from app.services.clock import at_local, local, now

router = APIRouter(prefix="/crm", tags=["crm"])
MAX = 500


def _q(actor: Actor, show_lost: bool, branch_id: int | None, manager_id: int | None, source: str | None, stage_id: int | None,
       q: str | None):
    stmt = (select(Lead).join(LeadStage, LeadStage.id == Lead.stage_id)
            .where(touches.underdone(show_lost), lead_filter(actor)))
    if branch_id:
        stmt = stmt.where(Lead.branch_id == branch_id)
    if manager_id:
        stmt = stmt.where((Lead.assignee_id == manager_id) | ((Lead.assignee_id.is_(None)) & (Lead.owner_id == manager_id)))
    if source:
        stmt = stmt.where(Lead.source == source)
    if stage_id:
        stmt = stmt.where(Lead.stage_id == stage_id)
    if q:
        stmt = stmt.where(icontains(Lead.full_name, q) | Lead.phone.contains(q.strip()))
    return stmt


@router.get("/underdone")
async def underdone(db: DB, actor: Actor = require("crm", "view"), days: int | None = Query(None, ge=1, le=3650),
                    show_lost: bool = False, branch_id: int | None = None, manager_id: int | None = None, source: str | None = None,
                    stage_id: int | None = None, no_task: bool = False, q: str | None = Query(None, max_length=100)) -> dict:
    leads = list(await db.scalars(_q(actor, show_lost, branch_id, manager_id, source, stage_id, q)
                                  .order_by(Lead.last_activity_at.desc().nullslast(), Lead.id.desc()).limit(3000)))
    info = await touches.contacts(db, [x.id for x in leads])
    t = now()
    if days:
        since = t - timedelta(days=days)
        leads = [x for x in leads if (info[x.id]["last_in"] or x.created_at) >= since]
    tasks: dict[int, tuple] = {}
    if leads:
        for lid, title, due in (await db.execute(select(Task.link_id, Task.title, Task.due_at).where(
                LEAD_TASK, OPEN, Task.link_id.in_([x.id for x in leads])).order_by(Task.due_at.desc()))).all():
            tasks[lid] = (title, due)
    if no_task:
        leads = [x for x in leads if x.id not in tasks]
    stages = {s.id: s for s in await db.scalars(select(LeadStage))}
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(
        {x.assignee_id or x.owner_id for x in leads if x.assignee_id or x.owner_id} or {-1})))).all())
    full = actor.can("students", "view_contacts") or actor.can("crm", "edit")
    rows = []
    for x in leads:
        c = info[x.id]
        last = touches.last_contact(x, c)
        st = stages.get(x.stage_id)
        task = tasks.get(x.id)
        rows.append({"id": x.id, "full_name": x.full_name, "phone": x.phone if full else mask_phone(x.phone), "branch_id": x.branch_id,
                     "source": x.source, "stage_id": x.stage_id, "stage_name": st.name if st else None, "stage_color": st.color if st else None,
                     "lost": bool(st and st.is_lost), "manager": users.get(x.assignee_id or x.owner_id),
                     "last_text": c["text"], "last_dir": c["dir"], "conversation_id": c["conv"], "last_contact_at": last,
                     "days_silent": max(0, (t - last).days), "touches": int((x.touch or {}).get("n") or 0), "no_write": x.no_write,
                     "task": {"title": task[0], "due_at": task[1]} if task else None})
    summary = {"total": len(rows), "no_task": sum(1 for r in rows if not r["task"]),
               "silent3": sum(1 for r in rows if r["days_silent"] > 3)}
    return {"summary": summary, "items": rows[:MAX], "more": max(0, len(rows) - MAX), "phones": actor.is_owner}


class BulkTaskIn(In):
    lead_ids: list[int] = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=255)
    due_at: datetime


@router.post("/underdone/tasks")
async def bulk_tasks(body: BulkTaskIn, db: DB, actor: Actor = require("crm", "edit")) -> dict:
    """«Поставить задачу одному или сразу нескольким клиентам». Each lead gets the task of the one who set it."""
    leads = list(await db.scalars(select(Lead).where(Lead.id.in_(set(body.lead_ids)), Lead.archived_at.is_(None), lead_filter(actor, "edit"))))
    if not leads:
        raise bad_request("Нет доступных лидов")
    for lead in leads:
        t = await _make(db, lead, actor.id, body.title, body.due_at, False)
        db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", actor_id=actor.id, meta={"task_id": t.id},
                         text=f"Задача на {body.due_at:%d.%m %H:%M}: {t.title}"))
        await _sync(db, lead)
    await write_audit(db, actor_id=actor.id, action="crm.bulk_task", entity="lead", entity_id=None, ip=actor.ip,
                      after={"leads": [x.id for x in leads], "title": body.title})
    await db.commit()
    return {"made": len(leads)}


@router.get("/underdone/phones")
async def phones(db: DB, actor: Actor = require("crm", "view"), days: int | None = Query(None, ge=1, le=3650), show_lost: bool = False,
                 branch_id: int | None = None, manager_id: int | None = None, source: str | None = None, stage_id: int | None = None) -> dict:
    """«Скопировать номера» (owner only)."""
    if not actor.is_owner:
        raise forbidden("Только владелец")
    leads = list(await db.scalars(_q(actor, show_lost, branch_id, manager_id, source, stage_id, None).limit(3000)))
    if days:
        info = await touches.contacts(db, [x.id for x in leads])
        since = now() - timedelta(days=days)
        leads = [x for x in leads if (info[x.id]["last_in"] or x.created_at) >= since]
    out = sorted({x.phone for x in leads if x.phone})
    await write_audit(db, actor_id=actor.id, action="crm.copy_phones", entity="lead", entity_id=None, ip=actor.ip, after={"count": len(out)})
    await db.commit()
    return {"phones": out}


# ---------- touch settings (owner) ----------
class TouchTexts(In):
    ru: str = Field(default="", max_length=1000)
    kk: str = Field(default="", max_length=1000)


class TouchCfgIn(In):
    enabled: bool = False
    branch_ids: list[int] = Field(default=[], max_length=20)
    days: list[int] = Field(default=[1, 3, 7], min_length=1, max_length=5)
    ai: bool = True
    texts: dict[str, TouchTexts] = Field(default={})


@router.get("/touches/settings")
async def touch_settings(db: DB, actor: Actor = require("crm", "view")) -> dict:
    cfg = await touches.config(db)
    return {**cfg, "defaults": touches.TEXTS, "can_edit": actor.is_owner}


@router.put("/touches/settings")
async def save_touch_settings(body: TouchCfgIn, db: DB, actor: Actor = require("crm", "view")) -> dict:
    if not actor.is_owner:
        raise forbidden("Только владелец")
    if any(d < 1 or d > 60 for d in body.days):
        raise bad_request("Срок касания: от 1 до 60 дней")
    before = await touches.config(db)
    cfg = await touches.save(db, {**body.model_dump(), "texts": {k: v.model_dump() for k, v in body.texts.items() if k.isdigit()}})
    await write_audit(db, actor_id=actor.id, action="crm.touches", entity="setting", entity_id=None, ip=actor.ip,
                      before={k: before.get(k) for k in ("enabled", "branch_ids", "days", "ai")},
                      after={k: cfg.get(k) for k in ("enabled", "branch_ids", "days", "ai")})
    await db.commit()
    return {**cfg, "defaults": touches.TEXTS, "can_edit": True}



# ---------- «Когда пишут» (ТЗ п. 3): when clients write and call, and how many got no answer ----------
@router.get("/when-write")
async def when_write(db: DB, date_from: date, date_to: date, actor: Actor = require("crm", "view"), branch_id: int | None = None,
                     channel: str = Query("all", pattern="^(all|whatsapp|instagram|calls)$")) -> dict:
    """A week grid (Mon..Sun × 0..23 h, school time). One обращение = a client's first message of the day in a chat, or an
    incoming call. «Без ответа»: nobody (manager or bot) wrote back within an hour; a call that was not answered."""
    if actor.scope("crm", "view") == OWN:
        raise forbidden("Только администратор и владелец")
    if date_to < date_from or (date_to - date_from).days > 366:
        raise bad_request("Период до года")
    start, end = at_local(date_from, time(0, 0)), at_local(date_to + timedelta(days=1), time(0, 0))
    grid = [[{"n": 0, "lost": 0} for _ in range(24)] for _ in range(7)]
    total = {"chats": 0, "calls": 0, "lost": 0}
    if channel != "calls":
        q = (select(ExternalMessage.conversation_id, ExternalMessage.at).join(Conversation, Conversation.id == ExternalMessage.conversation_id)
             .where(ExternalMessage.direction == "in", ExternalMessage.at >= start, ExternalMessage.at < end).order_by(ExternalMessage.at))
        if branch_id:
            q = q.where(Conversation.branch_id == branch_id)
        if channel != "all":
            q = q.where(Conversation.channel == channel)
        firsts: dict[tuple[int, date], datetime] = {}
        for cid, at in (await db.execute(q)).all():
            firsts.setdefault((cid, local(at).date()), at)
        outs: dict[int, list[datetime]] = {}
        if firsts:
            for cid, at in (await db.execute(select(ExternalMessage.conversation_id, ExternalMessage.at).where(
                    ExternalMessage.direction == "out", ExternalMessage.conversation_id.in_({c for c, _ in firsts}),
                    ExternalMessage.at >= start, ExternalMessage.at < end + timedelta(hours=1)))).all():
                outs.setdefault(cid, []).append(at)
        for (cid, _), at in firsts.items():
            lt = local(at)
            cell = grid[lt.weekday()][lt.hour]
            cell["n"] += 1
            total["chats"] += 1
            if not any(at < o <= at + timedelta(hours=1) for o in outs.get(cid, [])):
                cell["lost"] += 1
                total["lost"] += 1
    if channel in ("all", "calls"):
        q = select(PhoneCall.started_at, PhoneCall.answered, PhoneCall.line).where(
            PhoneCall.incoming.is_(True), PhoneCall.started_at >= start, PhoneCall.started_at < end)
        lines: dict[str, int] = {}
        if branch_id:
            lines = {re.sub(r"\D", "", b.phone or "")[-10:]: b.id for b in await db.scalars(select(Branch)) if b.phone}
        for at, answered, line in (await db.execute(q)).all():
            if branch_id and lines.get(re.sub(r"\D", "", line or "")[-10:]) != branch_id:
                continue
            lt = local(at)
            cell = grid[lt.weekday()][lt.hour]
            cell["n"] += 1
            total["calls"] += 1
            if not answered:
                cell["lost"] += 1
                total["lost"] += 1
    return {"grid": grid, "total": total}
