from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.query import icontains
from app.core.audit import diff, snapshot, write_audit
from app.core.deps import DB, Actor, require, require_staff
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.permissions import NETWORK
from app.core.schemas import In, ORM
from app.core.security import mask_phone, normalize_phone
from app.models import (
    Attendance, Attempt, Conversation, ExternalContact, Group, GroupMember, Lead, LeadEvent, LeadStage, LeadStageAccess, Lesson, Pipeline, Room,
    Student, StudentGuardian, User, UserBranch,
)
from app.models.identity import Role, RolePermission, UserKind, UserRole
from app.models.crm import LeadSource
from app.models.learning import LessonStatus, StudentStatus
from app.modules.crm.service import (
    create_lead, find_by_phone, find_client_by_phone, get_lead_scoped, lead_filter, merge_into_student,
    set_branch, stage_editable,
)
from app.modules.students.scope import get_student_scoped
from app.modules.students.router import add_guardian, upsert_portal_user
from app.modules.students.schemas import GuardianIn
from app.services import crm as crm_svc
from app.services.ad_campaigns import gate_code, needs_campaign
from app.services.clock import at_local, local, local_range, now, today
from app.services.values import setting

router = APIRouter(prefix="/crm", tags=["crm"])
BACKDATE_DAYS = 31  # how far back a lead may be dated when it is entered later


class StageOut(ORM):
    id: int
    code: str
    name: str
    color: str
    order: int
    is_won: bool
    is_lost: bool
    stale_after_hours: int | None = None
    work_hours: int | None = None
    hint: str | None = None
    # Built-in stages drive automation (trial booked, paid...): they can be renamed and recoloured, not removed.
    system: bool = False


class PipelineOut(ORM):
    id: int
    code: str
    name: str
    stages: list[StageOut] = []


class LeadIn(In):
    full_name: str = Field(min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    branch_id: int
    source: str = LeadSource.SALES
    age: int | None = Field(default=None, ge=2, le=99)
    parent_name: str | None = Field(default=None, max_length=255)
    parent_phone: str | None = Field(default=None, max_length=32)
    level_id: int | None = None
    notes: str | None = Field(default=None, max_length=4000)
    next_action_at: datetime | None = None
    assignee_id: int | None = None
    contacted_on: date | None = None  # the day the person got in touch, if the card is entered later


class LeadPatch(In):
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    age: int | None = None
    parent_name: str | None = Field(default=None, max_length=255)
    parent_phone: str | None = Field(default=None, max_length=32)
    level_id: int | None = None
    notes: str | None = Field(default=None, max_length=4000)
    next_action_at: datetime | None = None
    assignee_id: int | None = None
    is_hot: bool | None = None
    branch_id: int | None = None
    buy_on: date | None = None
    ad_campaign_id: str | None = Field(default=None, max_length=64)  # the ad campaign, picked by hand
    ad_creative_id: int | None = None  # the creative (ТЗ 26.12.2026): by its code, or by hand
    no_write: bool | None = None  # «Не писать» (owner's ТЗ 26.12.2026)
    birth_date: date | None = None  # birthday greetings (ТЗ 26.12.2026): the child's when child_name is set
    child_name: str | None = Field(default=None, max_length=120)
    no_greet: bool | None = None  # «Не поздравлять»
    source: str | None = Field(default=None, max_length=16)  # «Откуда узнал», changed by hand (owner 28.12.2026)


PATCH_TITLES = {"full_name": "имя", "phone": "телефон", "age": "возраст", "parent_name": "родитель",
                "parent_phone": "телефон родителя", "level_id": "уровень", "notes": "заметка", "next_action_at": "следующий шаг",
                "buy_on": "обещал оплатить", "no_write": "«Не писать»",
                "birth_date": "дата рождения", "child_name": "имя ребёнка", "no_greet": "«Не поздравлять»"}


NO_CAMPAIGN = "Выберите рекламную кампанию в карточке лида"


class LeadCard(BaseModel):
    id: int
    full_name: str
    phone: str | None
    age: int | None
    parent_name: str | None
    parent_phone: str | None
    branch_id: int | None
    pipeline_id: int
    stage_id: int
    stage_changed_at: datetime
    source: str
    owner_id: int | None
    owner_name: str | None = None
    assignee_id: int | None
    student_id: int | None
    level_id: int | None
    placement_score: int | None
    trial_lesson_id: int | None
    trial_at: datetime | None = None
    trial_teacher: str | None = None  # who gives the trial lesson (the substitute, if there is one)
    lost_reason: str | None
    lost_kind: str | None = None
    next_action_at: datetime | None
    buy_on: date | None = None
    last_activity_at: datetime | None
    notes: str | None
    is_hot: bool
    created_at: datetime
    stale: bool = False
    waiting_min: int | None = None
    channel: str | None = None
    conversation_id: int | None = None
    existing_student: dict | None = None  # a student (or a student's parent) already has this phone
    no_write: bool = False
    birth_date: date | None = None
    child_name: str | None = None
    no_greet: bool = False
    gift_until: date | None = None  # birthday gift: 10 % off the first month and a free trial until this day
    touches: int = 0  # repeated touches sent without an answer
    can_edit: bool = True  # False: the admin left this funnel stage to me for viewing only
    assignee_name: str | None = None
    unanswered: bool = False  # the client wrote last and nobody has answered yet
    unread: int = 0  # client messages nobody opened yet: the card goes to the top of its column and blinks
    free: bool = False  # the manager missed the deadline: every manager sees the lead, who works it first takes it
    work_due_at: datetime | None = None
    last_note: str | None = None  # the newest note / call written by a manager
    last_note_at: datetime | None = None
    task: dict | None = None  # the nearest open task on the lead; an open lead without one is shown as «Нет задачи»
    needs_task: bool = False
    archived_at: datetime | None = None  # in the «Архив» column (owner, 15.12.2026)
    ad_campaign_id: str | None = None  # the Meta campaign the lead came from: by code, auto or by hand (ТЗ 20.12.2026)
    ad_campaign_how: str | None = None
    ad_creative_id: int | None = None
    ad_creative_how: str | None = None
    needs_campaign: bool = False  # a «таргет» lead without a campaign stays on «Новая заявка»


class EventOut(ORM):
    id: int
    at: datetime
    kind: str
    text: str | None
    actor_id: int | None
    actor_name: str | None = None
    meta: dict


async def _card(db: DB, actor: Actor, lead: Lead) -> LeadCard:
    """One card, with a hint when the lead's phone already belongs to a student of the school."""
    c = (await _cards(db, actor, [lead]))[0]
    if lead.student_id is None and lead.archived_at is None:
        s = await find_client_by_phone(db, lead.phone) or await find_client_by_phone(db, lead.parent_phone)
        if s:
            c.existing_student = {"id": s.id, "full_name": s.full_name}
    return c


def _phone(actor: Actor, phone: str | None) -> str | None:
    return phone if actor.can("students", "view_contacts") or actor.can("crm", "edit") else mask_phone(phone)


async def _cards(db: DB, actor: Actor, leads: list[Lead]) -> list[LeadCard]:
    if not leads:
        return []
    stages = {s.id: s for s in await db.scalars(select(LeadStage))}
    owners = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_({x.owner_id for x in leads if x.owner_id} | {x.assignee_id for x in leads if x.assignee_id})))).all())
    conv_rows = (await db.execute(
        select(Conversation.id, Conversation.channel, Conversation.last_inbound_at, Conversation.unread, ExternalContact.lead_id,
               Conversation.last_message_at)
        .join(ExternalContact, ExternalContact.id == Conversation.contact_id)
        .where(ExternalContact.lead_id.in_([x.id for x in leads]))
    )).all()
    by_lead = {r[4]: r for r in conv_rows}
    trials = {r[0]: r for r in (await db.execute(
        select(Lesson.id, Lesson.starts_at, User.full_name)
        .outerjoin(User, User.id == func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id))
        .where(Lesson.id.in_({x.trial_lesson_id for x in leads if x.trial_lesson_id})))).all()}
    notes: dict[int, LeadEvent] = {}
    for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id.in_([x.id for x in leads]), crm_svc.manual_event())
                              .order_by(LeadEvent.id)):
        notes[e.lead_id] = e
    from app.models import Task
    from app.models.work import TaskStatus

    tasks: dict[int, Task] = {}
    for tk in await db.scalars(select(Task).where(Task.link_type == "lead", Task.link_id.in_([x.id for x in leads]), Task.archived_at.is_(None),
                                                  Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED))).order_by(Task.due_at.desc())):
        tasks[tk.link_id] = tk
    warn_min = int(await setting(db, "lead_first_reply_warn_min") or 30)
    target = await gate_code(db)
    from app.models import BirthdayCase
    gifts = dict((await db.execute(select(BirthdayCase.ref_id, func.max(BirthdayCase.discount_until)).where(
        BirthdayCase.kind == "lead", BirthdayCase.ref_id.in_([x.id for x in leads]), BirthdayCase.discount_until >= local(now()).date())
        .group_by(BirthdayCase.ref_id))).all())
    out = []
    t = now()
    for x in leads:
        st = stages.get(x.stage_id)
        c = LeadCard(**{k: getattr(x, k) for k in LeadCard.model_fields if hasattr(x, k)})
        c.touches = int((x.touch or {}).get("n") or 0)
        c.gift_until = gifts.get(x.id)
        c.phone, c.parent_phone = _phone(actor, x.phone), _phone(actor, x.parent_phone)
        c.owner_name = owners.get(x.owner_id)
        c.assignee_name = owners.get(x.assignee_id)
        c.can_edit = stage_editable(actor, x.stage_id)
        c.needs_campaign = bool(target and x.source == target and not x.ad_campaign_id)
        if tr := trials.get(x.trial_lesson_id):
            c.trial_at, c.trial_teacher = tr[1], tr[2]
        conv = by_lead.get(x.id)
        c.free = x.free_since is not None
        if tk := tasks.get(x.id):
            c.task = {"id": tk.id, "title": tk.title, "due_at": tk.due_at, "overdue": bool(tk.due_at and tk.due_at < t)}
        calm = bool(st and (st.is_won or st.is_lost or crm_svc.quiet(st)))
        c.needs_task = c.task is None and x.archived_at is None and not calm
        if n := notes.get(x.id):
            c.last_note, c.last_note_at = (n.text or "")[:200], n.at
        if conv:
            c.conversation_id, c.channel = conv[0], conv[1]
            c.unread = int(conv[3] or 0)
            c.unanswered = bool(conv[2] and conv[5] and conv[5] <= conv[2] and not calm)
            if conv[3] and conv[2] and not crm_svc.quiet(st):
                c.waiting_min = int((t - conv[2]).total_seconds() // 60)
        elif st and st.code == "new":
            c.waiting_min = int((t - x.created_at).total_seconds() // 60)
        stale_h = st.stale_after_hours if st else None
        c.stale = bool((c.waiting_min is not None and c.waiting_min >= warn_min) or
                       (stale_h and not calm and (t - x.stage_changed_at) > timedelta(hours=stale_h)))
        out.append(c)
    return out


@router.get("/pipelines", response_model=list[PipelineOut])
async def pipelines(db: DB, actor: Actor = require("crm", "view")) -> list[PipelineOut]:
    out = []
    for p in await db.scalars(select(Pipeline).where(Pipeline.archived_at.is_(None)).order_by(Pipeline.id)):
        o = PipelineOut.model_validate(p)
        o.stages = [_stage_out(s) for s in await db.scalars(
            select(LeadStage).where(LeadStage.pipeline_id == p.id, LeadStage.archived_at.is_(None)).order_by(LeadStage.order))]
        out.append(o)
    return out


SYSTEM_STAGES = {"new", "contacted", "trial_booked", "trial_done", "paid", "lost", "left", crm_svc.OLD}


def _tail(st: LeadStage) -> int:
    """Columns that stay at the end: won and lost, and «Старый лид» after them."""
    return 2 if crm_svc.quiet(st) else 1 if (st.is_won or st.is_lost) else 0


def _stage_out(st: LeadStage) -> StageOut:
    o = StageOut.model_validate(st)
    o.system = st.code in SYSTEM_STAGES or st.is_won or st.is_lost
    return o


class StageIn(In):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#5B6782", pattern=r"^#[0-9A-Fa-f]{6}$")
    stale_after_hours: int | None = Field(default=None, ge=1, le=24 * 365)
    # hours for the manager to work a lead on this stage, then the lead is free for everyone; empty = no control
    work_hours: int | None = Field(default=None, ge=1, le=24 * 30)
    # what to do on this stage: shown under the column's name; left out = not changed
    hint: str | None = Field(default=None, max_length=500)


@router.post("/pipelines/{pipeline_id}/stages", response_model=StageOut, status_code=201)
async def add_stage(pipeline_id: int, body: StageIn, db: DB, actor: Actor = require("settings", "edit")) -> StageOut:
    """A new column goes before the final ones (won / lost)."""
    p = await db.get(Pipeline, pipeline_id)
    if p is None or p.archived_at is not None:
        raise not_found("Воронка")
    stages = list(await db.scalars(select(LeadStage).where(LeadStage.pipeline_id == p.id, LeadStage.archived_at.is_(None))
                                   .order_by(LeadStage.order)))
    pos = next((i for i, x in enumerate(stages) if _tail(x)), len(stages))
    n = await db.scalar(select(func.count()).select_from(LeadStage).where(LeadStage.pipeline_id == p.id))
    st = LeadStage(pipeline_id=p.id, name=body.name.strip(), code=f"custom_{p.id}_{n + 1}", color=body.color,
                   stale_after_hours=body.stale_after_hours, work_hours=body.work_hours, order=pos,
                   hint=(body.hint or "").strip() or None)
    stages.insert(pos, st)
    db.add(st)
    for i, x in enumerate(stages):
        x.order = i
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="lead_stage.create", entity="lead_stage", entity_id=st.id, ip=actor.ip,
                      after={"name": st.name, "pipeline": p.code})
    await db.commit()
    return _stage_out(st)


@router.patch("/stages/{stage_id}", response_model=StageOut)
async def edit_stage(stage_id: int, body: StageIn, db: DB, actor: Actor = require("settings", "edit")) -> StageOut:
    st = await db.get(LeadStage, stage_id)
    if st is None or st.archived_at is not None:
        raise not_found("Этап")
    before = snapshot(st, ["name", "color", "stale_after_hours", "work_hours", "hint"])
    st.name, st.color, st.stale_after_hours = body.name.strip(), body.color, body.stale_after_hours
    if "hint" in body.model_fields_set:
        st.hint = (body.hint or "").strip() or None
    if not (st.is_won or st.is_lost):
        st.work_hours = body.work_hours
    if crm_svc.quiet(st):
        st.stale_after_hours = st.work_hours = None
    b, a = diff(before, snapshot(st, list(before)))
    await write_audit(db, actor_id=actor.id, action="lead_stage.update", entity="lead_stage", entity_id=st.id, ip=actor.ip,
                      before=b, after=a)
    await db.commit()
    return _stage_out(st)


class StageOrderIn(In):
    stage_ids: list[int] = Field(min_length=1, max_length=50)


@router.put("/pipelines/{pipeline_id}/order", response_model=list[StageOut])
async def order_stages(pipeline_id: int, body: StageOrderIn, db: DB, actor: Actor = require("settings", "edit")) -> list[StageOut]:
    """New column order. Final stages (won / lost) always stay at the end."""
    stages = {x.id: x for x in await db.scalars(select(LeadStage).where(LeadStage.pipeline_id == pipeline_id,
                                                                         LeadStage.archived_at.is_(None)))}
    if set(body.stage_ids) != set(stages) or len(body.stage_ids) != len(stages):
        raise bad_request("Список этапов не совпадает — обновите страницу")
    ordered = [stages[i] for i in body.stage_ids]
    ordered = sorted(ordered, key=_tail)
    for i, x in enumerate(ordered):
        x.order = i
    await write_audit(db, actor_id=actor.id, action="lead_stage.order", entity="pipeline", entity_id=pipeline_id, ip=actor.ip,
                      after={"order": [x.name for x in ordered]})
    await db.commit()
    return [_stage_out(x) for x in ordered]


@router.post("/stages/{stage_id}/archive", status_code=204)
async def archive_stage(stage_id: int, db: DB, actor: Actor = require("settings", "edit")) -> None:
    st = await db.get(LeadStage, stage_id)
    if st is None or st.archived_at is not None:
        raise not_found("Этап")
    if _stage_out(st).system:
        raise bad_request("Это встроенный этап, на нём работает автоматика. Его можно переименовать, но не убрать")
    if await db.scalar(select(Lead.id).where(Lead.stage_id == st.id, Lead.archived_at.is_(None)).limit(1)):
        raise bad_request("В этом этапе есть лиды — сначала перенесите их в другой этап")
    st.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="lead_stage.archive", entity="lead_stage", entity_id=st.id, ip=actor.ip,
                      before={"name": st.name})
    await db.commit()


def _filtered(stmt, branch_id: int | None, source: str | None, owner_id: int | None, q: str | None):
    if branch_id:
        stmt = stmt.where((Lead.branch_id == branch_id) | Lead.branch_id.is_(None))
    if source:
        stmt = stmt.where(Lead.source == source)
    if owner_id:
        stmt = stmt.where(Lead.owner_id == owner_id)
    if q:
        stmt = stmt.where(icontains(Lead.full_name, q))
    return stmt


@router.get("/board")
async def board(db: DB, actor: Actor = require("crm", "view"), pipeline: str = "main", branch_id: int | None = None,
                source: str | None = None, owner_id: int | None = None, q: str | None = None) -> dict:
    p = await db.scalar(select(Pipeline).where(Pipeline.code == pipeline))
    if p is None:
        raise not_found("Воронка")
    stmt = _filtered(select(Lead).where(Lead.pipeline_id == p.id, Lead.archived_at.is_(None), lead_filter(actor)),
                     branch_id, source, owner_id, q)
    # Closed columns only show the last 30 days.
    stages = list(await db.scalars(select(LeadStage).where(LeadStage.pipeline_id == p.id, LeadStage.archived_at.is_(None))
                                   .order_by(LeadStage.order)))
    cols = []
    for st in stages:
        if st.id in actor.stage_hidden:
            continue
        s2 = stmt.where(Lead.stage_id == st.id)
        if st.is_won or st.is_lost:
            s2 = s2.where(Lead.stage_changed_at >= now() - timedelta(days=30))
        total = await db.scalar(select(func.count()).select_from(s2.subquery()))
        # Owner, 17.12.2026: a lead whose client just wrote jumps to the top of its column until the chat is opened.
        unread_at = (select(func.max(Conversation.last_inbound_at))
                     .join(ExternalContact, ExternalContact.id == Conversation.contact_id)
                     .where(ExternalContact.lead_id == Lead.id, Conversation.unread > 0)
                     .correlate(Lead).scalar_subquery())
        leads = list(await db.scalars(s2.order_by(unread_at.desc().nulls_last(), Lead.is_hot.desc(),
                                                  Lead.stage_changed_at.desc()).limit(100)))
        cols.append({"stage": StageOut.model_validate(st).model_dump(), "total": total,
                     "leads": [c.model_dump() for c in await _cards(db, actor, leads)]})
    # Owner, 15.12.2026: the last column «Архив» — leads taken out of work, newest first; a card can be brought back.
    arch = _filtered(select(Lead).where(Lead.pipeline_id == p.id, Lead.archived_at.is_not(None), lead_filter(actor)),
                     branch_id, source, owner_id, q)
    total = await db.scalar(select(func.count()).select_from(arch.subquery()))
    leads = list(await db.scalars(arch.order_by(Lead.archived_at.desc()).limit(100)))
    cards = await _cards(db, actor, leads)
    for c in cards:
        c.waiting_min, c.unanswered, c.stale, c.free, c.needs_task = None, False, False, False, False
    cols.append({"stage": {"id": 0, "code": "archive", "name": "Архив", "color": "#8A94A6", "order": 9999, "is_won": False,
                           "is_lost": False, "system": True}, "total": total, "leads": [c.model_dump() for c in cards]})
    return {"pipeline": {"id": p.id, "code": p.code, "name": p.name}, "columns": cols}


@router.post("/leads", response_model=LeadCard, status_code=201)
async def new_lead(body: LeadIn, db: DB, actor: Actor = require("crm", "create")) -> LeadCard:
    actor.ensure_branch("crm", "create", body.branch_id)
    if not await valid_source(db, body.source):
        raise bad_request("Неизвестный источник")
    phone = normalize_phone(body.phone) if body.phone else None
    if dup := await find_by_phone(db, phone):
        raise conflict(f"Лид с этим телефоном уже есть: #{dup.id} {dup.full_name}")
    if body.contacted_on and not (today() - timedelta(days=BACKDATE_DAYS) <= body.contacted_on <= today()):
        raise bad_request(f"Дата обращения — сегодня или не раньше чем {BACKDATE_DAYS} день назад")
    lead = await create_lead(db, contacted_on=body.contacted_on, full_name=body.full_name, phone=phone, branch_id=body.branch_id, source=body.source,
                             owner_id=actor.id, assignee_id=body.assignee_id or actor.id, age=body.age,
                             parent_name=body.parent_name,
                             parent_phone=normalize_phone(body.parent_phone) if body.parent_phone else None,
                             level_id=body.level_id, notes=body.notes, next_action_at=body.next_action_at)
    await write_audit(db, actor_id=actor.id, action="lead.create", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, after={"full_name": lead.full_name, "source": lead.source})
    from app.services import lead_chat
    await lead_chat.link(db, lead)  # owner 18.12.2026: the client's WhatsApp/Instagram dialog shows in the card
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


@router.get("/students/{student_id}/leads")
async def leads_of_student(student_id: int, db: DB, actor: Actor = require("crm", "view")) -> dict:
    """«Лид» in the student's card (owner, 11.12.2026): the lead(s) this student came from with the whole history.
    Staff with the CRM only; the cabinet and the app have no such call. Leads outside the actor's CRM scope are counted."""
    s = await get_student_scoped(db, actor, student_id)
    total = await db.scalar(select(func.count(Lead.id)).where(Lead.student_id == s.id)) or 0
    leads = list(await db.scalars(select(Lead).where(Lead.student_id == s.id, lead_filter(actor)).order_by(Lead.id.desc())))
    cards = await _cards(db, actor, leads) if leads else []
    stages = dict((await db.execute(select(LeadStage.id, LeadStage.name).where(LeadStage.id.in_({x.stage_id for x in leads} or {-1})))).all())
    events = list(await db.scalars(select(LeadEvent).where(LeadEvent.lead_id.in_([x.id for x in leads] or [-1]))
                                   .order_by(LeadEvent.id.desc()).limit(2000)))
    names = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_({e.actor_id for e in events if e.actor_id} or {-1})))).all())
    by: dict[int, list[dict]] = {}
    for e in events:
        o = EventOut.model_validate(e)
        o.actor_name = names.get(e.actor_id)
        by.setdefault(e.lead_id, []).append(o.model_dump())
    return {"items": [{"lead": c.model_dump(), "stage_name": stages.get(c.stage_id), "events": by.get(c.id, [])} for c in cards],
            "hidden": total - len(leads)}


@router.get("/leads/{lead_id}")
async def lead_card(lead_id: int, db: DB, actor: Actor = require("crm", "view")) -> dict:
    lead = await get_lead_scoped(db, actor, lead_id)
    events = await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id).order_by(LeadEvent.id.desc()).limit(200))
    attempts = await db.scalars(select(Attempt).where(Attempt.lead_id == lead.id).order_by(Attempt.id.desc()))
    events = list(events)
    names = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_({e.actor_id for e in events if e.actor_id})))).all())
    out = []
    for e in events:
        o = EventOut.model_validate(e)
        o.actor_name = names.get(e.actor_id)
        out.append(o.model_dump())
    return {"lead": (await _card(db, actor, lead)).model_dump(),
            "events": out,
            "tests": [{"id": a.id, "score": a.score, "level_id": a.recommended_level_id, "at": a.finished_at} for a in attempts]}


@router.patch("/leads/{lead_id}", response_model=LeadCard)
async def patch_lead(lead_id: int, body: LeadPatch, db: DB, actor: Actor = require("crm", "edit")) -> LeadCard:
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    fields = list(LeadPatch.model_fields)
    before = snapshot(lead, fields)
    data = body.model_dump(exclude_unset=True)
    if "full_name" in data:
        data["full_name"] = (data["full_name"] or "").strip()
        if not data["full_name"]:
            raise bad_request("Укажите имя")
    if branch := data.pop("branch_id", None):
        actor.ensure_branch("crm", "edit", branch)
        await set_branch(db, lead, branch, actor.id)
    if "ad_campaign_id" in data:
        from app.models import AdCampaign, AdInsight

        cid = (data["ad_campaign_id"] or "").strip() or None
        if cid and not (await db.scalar(select(AdInsight.id).where(AdInsight.campaign_id == cid).limit(1))
                        or await db.scalar(select(AdCampaign.id).where(AdCampaign.campaign_id == cid))):
            raise not_found("Кампания")
        data["ad_campaign_id"] = cid
        if cid != lead.ad_campaign_id:
            lead.ad_campaign_how = "manual" if cid else None
            name = await db.scalar(select(AdInsight.campaign_name).where(AdInsight.campaign_id == cid)
                                   .order_by(AdInsight.day.desc()).limit(1)) if cid else None
            db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text=f"Кампания: {name or cid or 'не выбрана'}",
                             actor_id=actor.id, meta={"ad_campaign_id": cid}))
    if "ad_creative_id" in data:
        from app.models import AdCreative

        crid = data["ad_creative_id"] or None
        cr = await db.get(AdCreative, crid) if crid else None
        if crid and (cr is None or cr.archived_at is not None):
            raise not_found("Креатив")
        data["ad_creative_id"] = crid
        if crid != lead.ad_creative_id:
            lead.ad_creative_how = "manual" if crid else None
            db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text=f"Креатив: {cr.code if cr else 'не выбран'}",
                             actor_id=actor.id, meta={"ad_creative_id": crid}))
    if "source" in data:
        if not data["source"]:
            data.pop("source")
        elif data["source"] != lead.source:
            if not await valid_source(db, data["source"]):
                raise bad_request("Неизвестный источник")
            names = {x.code: x.name for x in await list_sources(db)}
            db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", actor_id=actor.id, meta={"source": data["source"], "was": lead.source},
                             text=f"Источник: {names.get(lead.source, lead.source)} → {names.get(data['source'], data['source'])}"))
    if "assignee_id" in data and not data["assignee_id"]:
        raise bad_request("Лид не остаётся без ответственного: выберите другого сотрудника")
    if data.get("assignee_id"):
        who = await db.get(User, data["assignee_id"])
        if who is None or who.kind != UserKind.STAFF or not who.is_active or who.archived_at is not None:
            raise bad_request("Ответственным может быть только работающий сотрудник")
    for k in ("phone", "parent_phone"):
        if data.get(k):
            data[k] = normalize_phone(data[k])
    if data.get("assignee_id") and data["assignee_id"] != lead.assignee_id:
        lead.free_since = None  # a responsible person was named by hand
    for k, v in data.items():
        setattr(lead, k, v)
    lead.last_activity_at = now()
    b, a = diff(before, snapshot(lead, fields))
    changed = [title for k, title in PATCH_TITLES.items() if k in a]
    if "assignee_id" in a:
        who = await db.get(User, lead.assignee_id) if lead.assignee_id else None
        db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text=f"Ответственный: {who.full_name if who else 'не назначен'}",
                         actor_id=actor.id, meta={"assignee_id": lead.assignee_id}))
    if changed:
        db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text="Изменено: " + ", ".join(changed), actor_id=actor.id, meta={}))
    await write_audit(db, actor_id=actor.id, action="lead.update", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, before=b, after=a)
    if "phone" in a:
        from app.services import lead_chat
        await lead_chat.link(db, lead)
    if a.get("no_write"):
        from app.services import touches
        await touches.stop(db, lead, "«Не писать»")
    await db.commit()
    return await _card(db, actor, lead)


class StageIn(In):
    stage_id: int
    lost_kind: str | None = None
    lost_reason: str | None = Field(default=None, max_length=255)


def _lost(kind: str | None, note: str | None) -> tuple[str, str | None]:
    """A refusal: one reason of the list is a must, the manager's comment is up to him (owner, 11.12.2026)."""
    if kind not in crm_svc.LOST_PICK:
        raise bad_request("Выберите причину отказа из списка")
    return kind, (note or "").strip() or None


@router.post("/leads/{lead_id}/stage", response_model=LeadCard)
async def change_stage(lead_id: int, body: StageIn, db: DB, actor: Actor = require("crm", "edit")) -> LeadCard:
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    st = await db.get(LeadStage, body.stage_id)
    if st is None or st.archived_at:
        raise not_found("Этап")
    kind, note = _lost(body.lost_kind, body.lost_reason) if st.is_lost else (None, None)
    if st.is_lost:
        from app.services import touches
        if why := await touches.lost_blocked(db, lead, kind):
            raise bad_request(why)
    if st.code == "trial_done":
        raise bad_request("«Пришёл на пробный» ставит учитель отметкой посещаемости")
    if not st.is_lost and st.code != "new" and not crm_svc.quiet(st) and await needs_campaign(db, lead):
        raise bad_request(NO_CAMPAIGN)
    if not crm_svc.quiet(st):  # a refusal that goes to «Старый лид» keeps its reason
        lead.lost_kind, lead.lost_reason = kind, note
    if st.id != lead.stage_id:
        await crm_svc.worked(db, lead, actor.id)
    await crm_svc.move(db, lead, st, actor.id, f"{st.name}" + (f": {crm_svc.lost_text(kind, note)}" if kind else ""))
    await write_audit(db, actor_id=actor.id, action="lead.stage", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, after={"stage": st.code, "reason": note, "kind": kind})
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


class LostIn(In):
    lost_kind: str
    lost_reason: str | None = Field(default=None, max_length=255)


@router.post("/leads/{lead_id}/lost-reason", response_model=LeadCard)
async def set_lost_reason(lead_id: int, body: LostIn, db: DB, actor: Actor = require("crm", "edit")) -> LeadCard:
    """The reason of a refusal is chosen or corrected on a lead that already stands on «Отказ»."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    st = await db.get(LeadStage, lead.stage_id)
    if st is None or not st.is_lost:
        raise bad_request("Причина отказа — только у лида на этапе «Отказ»")
    kind, note = _lost(body.lost_kind, body.lost_reason)
    before = {"kind": lead.lost_kind, "reason": lead.lost_reason}
    lead.lost_kind, lead.lost_reason = kind, note
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text=f"Причина отказа: {crm_svc.lost_text(kind, note)}", actor_id=actor.id, meta={}))
    await write_audit(db, actor_id=actor.id, action="lead.lost_reason", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, before=before, after={"kind": kind, "reason": note})
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


class EventIn(In):
    kind: str = Field(pattern="^(call|note|meeting)$")
    text: str = Field(min_length=1, max_length=4000)
    result: str | None = Field(default=None, pattern="^(booked|thinking|no_answer|refused|callback)$")
    next_action_at: datetime | None = None


@router.post("/leads/{lead_id}/events", response_model=EventOut, status_code=201)
async def add_event(lead_id: int, body: EventIn, db: DB, actor: Actor = require("crm", "edit")) -> EventOut:
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    e = LeadEvent(lead_id=lead.id, at=now(), kind=body.kind, text=body.text, actor_id=actor.id, meta={"result": body.result})
    db.add(e)
    lead.last_activity_at = now()
    if body.next_action_at:
        lead.next_action_at = body.next_action_at
    if body.kind == "call":
        await crm_svc.got_in_touch(db, lead, actor.id, answered=body.result != "no_answer")
    await crm_svc.worked(db, lead, actor.id, reached=not (body.kind == "call" and body.result == "no_answer"))
    await db.commit()
    return EventOut.model_validate(e)


@router.delete("/leads/{lead_id}/events/{event_id}", status_code=204)
async def delete_event(lead_id: int, event_id: int, db: DB, actor: Actor = require("students", "archive")) -> None:
    """A wrongly entered action leaves the lead's history (owner / branch admin only); the audit log keeps who removed what."""
    lead = await get_lead_scoped(db, actor, lead_id)
    e = await db.get(LeadEvent, event_id)
    if e is None or e.lead_id != lead.id:
        raise not_found("Запись истории")
    if e.kind == "created":
        raise bad_request("Запись о создании лида не удаляется")
    await write_audit(db, actor_id=actor.id, action="lead.event_delete", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, before={"event_id": e.id, "kind": e.kind, "text": e.text, "at": e.at.isoformat(), "actor_id": e.actor_id})
    await db.delete(e)
    await db.commit()


@router.delete("/leads/{lead_id}/trial", response_model=LeadCard)
async def delete_trial(lead_id: int, db: DB, actor: Actor = require("students", "archive")) -> LeadCard:
    """A trial booked by mistake is removed (owner / branch admin only): the lead is free to be booked again."""
    lead = await get_lead_scoped(db, actor, lead_id)
    if not lead.trial_lesson_id:
        raise bad_request("У лида нет записи на пробный")
    lesson = await db.get(Lesson, lead.trial_lesson_id)
    if await db.scalar(select(Attendance.id).where(Attendance.lesson_id == lead.trial_lesson_id, Attendance.lead_id == lead.id).limit(1)):
        raise conflict("Лид уже отмечен в посещаемости этого урока. Сначала уберите отметку")
    others = await db.scalar(select(func.count()).select_from(Lead).where(Lead.trial_lesson_id == lead.trial_lesson_id, Lead.id != lead.id))
    if lesson is not None and lesson.is_trial and lesson.status == LessonStatus.PLANNED and not others:
        lesson.status, lesson.cancel_reason = LessonStatus.CANCELLED, "Запись на пробный удалена"
    before = {"lesson_id": lead.trial_lesson_id, "stage_id": lead.stage_id}
    lead.trial_lesson_id = None
    # the wrong booking and its stage lines leave the visible history
    for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id, LeadEvent.kind.in_(("trial", "stage")))):
        if (e.text or "").startswith(("Записан на пробный", "Пробный перенесён")):
            await db.delete(e)
    cur = await db.get(LeadStage, lead.stage_id)
    if cur is not None and cur.code in ("trial_booked", "trial_done"):
        back = await db.scalar(select(LeadStage).where(LeadStage.pipeline_id == lead.pipeline_id, LeadStage.code == "contacted",
                                                       LeadStage.archived_at.is_(None)))
        if back is not None:
            lead.stage_id, lead.stage_changed_at = back.id, now()
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text="Запись на пробный удалена как ошибочная", actor_id=actor.id, meta={}))
    await write_audit(db, actor_id=actor.id, action="lead.trial_delete", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, before=before, after={"stage_id": lead.stage_id})
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


class TrialIn(In):
    lesson_id: int
    notify: bool = True


async def _book_trial(db: DB, actor: Actor, lead: Lead, lesson: Lesson, notify: bool, campaign: bool = True) -> None:
    """Put the lead on this lesson as a trial visitor: stage, history, the WhatsApp note."""
    if campaign and await needs_campaign(db, lead):
        raise bad_request(NO_CAMPAIGN)
    old_id = lead.trial_lesson_id
    lead.trial_lesson_id = lesson.id
    lead.lost_kind = None
    lead.lost_reason = None  # a lead from «Отказ» booked again is back in work; the refusal stays in the history
    if old_id and old_id != lesson.id:
        # an individual trial made just for this lead and now moved: its old slot is released
        old = await db.get(Lesson, old_id)
        others = await db.scalar(select(func.count()).select_from(Lead).where(Lead.trial_lesson_id == old_id, Lead.id != lead.id))
        if (old is not None and old.is_trial and old.status == LessonStatus.PLANNED and not others):
            old.status, old.cancel_reason = LessonStatus.CANCELLED, "Пробный перенесён"
    st = await crm_svc.stage_by_code(db, "main", "trial_booked")
    loc = local(lesson.starts_at)
    if lead.stage_id == st.id:  # re-booked: the stage stays, the history still shows who moved the trial and where
        db.add(LeadEvent(lead_id=lead.id, at=now(), kind="trial", text=f"Пробный перенесён на {loc:%d.%m %H:%M}",
                         actor_id=actor.id, meta={"lesson_id": lesson.id}))
    await crm_svc.move(db, lead, st, actor.id, f"Записан на пробный {loc:%d.%m %H:%M}"
                       + (" (индивидуально)" if lesson.is_trial else ""))
    await crm_svc.worked(db, lead, actor.id)
    await write_audit(db, actor_id=actor.id, action="lead.trial", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, after={"lesson_id": lesson.id})


async def _trial_branch(db: DB, actor: Actor, lead: Lead, branch_id: int) -> None:
    if lead.branch_id is None or (branch_id != lead.branch_id and actor.scope("crm", "edit") == NETWORK):
        actor.ensure_branch("crm", "edit", branch_id)
        await set_branch(db, lead, branch_id, actor.id)  # the trial decides the branch
    elif branch_id != lead.branch_id:
        raise forbidden("Урок другого филиала")


@router.post("/leads/{lead_id}/trial", response_model=LeadCard)
async def book_trial(lead_id: int, body: TrialIn, db: DB, actor: Actor = require("crm", "edit")) -> LeadCard:
    """ТЗ 9.2: book the trial right into a group lesson (room capacity checked)."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    lesson = await db.get(Lesson, body.lesson_id)
    # A trial can be entered late (old leads typed in by hand): a lesson up to a month back, held or not.
    if lesson is None or lesson.status == LessonStatus.CANCELLED or lesson.starts_at < now() - timedelta(days=BACKDATE_DAYS):
        raise bad_request("Выберите урок не старше месяца")
    await _trial_branch(db, actor, lead, lesson.branch_id)
    if lesson.starts_at > now():
        from app.services import plan as plan_svc

        if block := (await plan_svc.test_day(db, [lesson])).get(lesson.id):
            # owner 15.12: a group writing its final or progress test takes no trial visitors that day
            raise conflict(f"У группы в этот день {block}: пробного записать нельзя")
    room = await db.get(Room, lesson.room_id)
    members = await db.scalar(select(func.count()).select_from(GroupMember).where(
        GroupMember.group_id == lesson.group_id, GroupMember.left_on.is_(None))) if lesson.group_id else 1
    trials = await db.scalar(select(func.count()).select_from(Lead).where(Lead.trial_lesson_id == lesson.id, Lead.id != lead.id))
    if room and lesson.starts_at > now() and members + trials + 1 > room.capacity:  # a past lesson has already been held
        raise conflict(f"В кабинете нет мест: {members + trials}/{room.capacity}")
    group = await db.get(Group, lesson.group_id) if lesson.group_id else None
    if group and group.capacity and lesson.starts_at > now() and members + trials + 1 > group.capacity:
        # owner 14.12: a full group (12 of 12) takes no trial visitors
        raise conflict(f"В группе нет мест: {members + trials}/{group.capacity}")
    await _book_trial(db, actor, lead, lesson, body.notify)
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


# ---------- individual trial: the teacher's free windows ----------
SLOT_STEP = 30  # minutes between the offered start times
DAY_FROM, DAY_TO = time(8, 0), time(21, 0)  # windows are offered inside these hours


class SlotOut(BaseModel):
    starts_at: datetime
    ends_at: datetime
    room_id: int
    room_name: str


async def _free_slots(db: DB, teacher_id: int, branch_id: int, day: date, minutes: int) -> list[SlotOut]:
    """Start times on that day when the teacher has no lesson and the branch has a free room."""
    d0 = at_local(day, time(0))
    d1 = d0 + timedelta(days=1)
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == branch_id, Room.archived_at.is_(None),
                                                    Room.status == "active").order_by(Room.name)))
    rooms.sort(key=lambda r: bool(r.teacher_rate))  # a room with its own teacher pay is offered last
    busy = (await db.execute(select(Lesson.starts_at, Lesson.ends_at, Lesson.room_id,
                                    func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id))
                             .where(Lesson.status != LessonStatus.CANCELLED, Lesson.starts_at < d1, Lesson.ends_at > d0))).all()
    out: list[SlotOut] = []
    s = at_local(day, DAY_FROM)
    last = at_local(day, DAY_TO)
    t = now() - timedelta(days=BACKDATE_DAYS)  # a past window is offered too: the trial may be entered late
    while s + timedelta(minutes=minutes) <= last:
        e = s + timedelta(minutes=minutes)
        if s > t and not any(b[3] == teacher_id and b[0] < e and b[1] > s for b in busy):
            taken = {b[2] for b in busy if b[0] < e and b[1] > s}
            room = next((r for r in rooms if r.id not in taken), None)
            if room is not None:
                out.append(SlotOut(starts_at=s, ends_at=e, room_id=room.id, room_name=room.name))
        s += timedelta(minutes=SLOT_STEP)
    return out


@router.get("/trial-slots", response_model=list[SlotOut])
async def trial_slots(teacher_id: int, branch_id: int, day: date, db: DB, minutes: int = Query(default=60, ge=30, le=120),
                      actor: Actor = require("crm", "edit")) -> list[SlotOut]:
    if day < today() - timedelta(days=BACKDATE_DAYS) or day > today() + timedelta(days=60):
        return []
    return await _free_slots(db, teacher_id, branch_id, day, minutes)


class TrialIndividualIn(In):
    teacher_id: int
    branch_id: int
    starts_at: datetime
    minutes: int = Field(default=60, ge=30, le=120)
    notify: bool = True


@router.post("/leads/{lead_id}/trial-individual", response_model=LeadCard)
async def book_individual_trial(lead_id: int, body: TrialIndividualIn, db: DB, actor: Actor = require("crm", "edit")) -> LeadCard:
    """An individual trial: a new lesson of the teacher in one of his free windows, with a free room of the branch."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    teacher = await db.get(User, body.teacher_id)
    if teacher is None or teacher.kind != UserKind.STAFF or not teacher.is_active or teacher.archived_at is not None:
        raise bad_request("Учитель не найден")
    if not await db.scalar(select(UserBranch.id).where(UserBranch.user_id == teacher.id, UserBranch.branch_id == body.branch_id)):
        raise bad_request("Учитель не работает в этом филиале")
    await _trial_branch(db, actor, lead, body.branch_id)
    day = local(body.starts_at).date()
    slot = next((x for x in await _free_slots(db, teacher.id, body.branch_id, day, body.minutes)
                 if x.starts_at == body.starts_at), None)
    if slot is None:
        raise conflict("Это время уже занято. Выберите другое окно")
    lesson = Lesson(branch_id=body.branch_id, teacher_id=teacher.id, room_id=slot.room_id, starts_at=slot.starts_at,
                    ends_at=slot.ends_at, topic=f"Пробный: {lead.full_name}", is_trial=True)
    db.add(lesson)
    try:
        await db.flush()
    except IntegrityError:
        raise conflict("Это время уже занято. Выберите другое окно") from None
    await _book_trial(db, actor, lead, lesson, body.notify)
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


class ConvertIn(In):
    birth_date: date | None = None
    create_account: bool = True
    guardian: GuardianIn | None = None


@router.post("/leads/{lead_id}/convert")
async def convert(lead_id: int, body: ConvertIn, db: DB, actor: Actor = require("students", "create")) -> dict:
    """Office manager turns the lead into a student card; the sale itself is the first payment."""
    lead = await get_lead_scoped(db, actor, lead_id, "view")
    if lead.student_id:
        return {"student_id": lead.student_id}
    stage = await db.get(LeadStage, lead.stage_id)
    if stage is None or not stage.is_won:
        # The students list holds real students only: until the payment the person stays a lead, the trial included.
        raise bad_request("Карточка ученика создаётся после оплаты: переведите лида в «Оплатил»")
    if lead.branch_id is None:
        raise bad_request("Сначала выберите филиал лида")
    actor.ensure_branch("students", "create", lead.branch_id)
    s = Student(full_name=lead.full_name, phone=lead.phone, branch_id=lead.branch_id, level_id=lead.level_id,
                status=StudentStatus.TRIAL if lead.trial_lesson_id else StudentStatus.LEAD, source=lead.source,
                sales_user_id=lead.owner_id, lead_id=lead.id, birth_date=body.birth_date)
    db.add(s)
    await db.flush()
    if body.create_account and lead.phone and (lead.age or 18) >= 7:
        u = await upsert_portal_user(db, lead.phone, lead.full_name, "student")
        s.user_id = u.id
    guardian = body.guardian or (GuardianIn(full_name=lead.parent_name, phone=lead.parent_phone)
                                 if lead.parent_name and lead.parent_phone else None)
    if guardian:
        await add_guardian(db, s, guardian)
    lead.student_id = s.id
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="sale", text="Создана карточка ученика", actor_id=actor.id,
                     meta={"student_id": s.id}))
    await write_audit(db, actor_id=actor.id, action="lead.convert", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, after={"student_id": s.id})
    await db.commit()
    return {"student_id": s.id}


class LinkStudentIn(In):
    student_id: int


@router.post("/leads/{lead_id}/link-student")
async def link_student(lead_id: int, body: LinkStudentIn, db: DB, actor: Actor = require("crm", "edit")) -> dict:
    """«Существующий ученик»: the lead is a student who wrote from Instagram/WhatsApp. No second card is made."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    if lead.student_id:
        raise conflict("По этому лиду уже создана карточка ученика")
    if lead.archived_at is not None:
        raise conflict("Лид в архиве")
    # Owner, 15.12.2026: the sales department may do it too — they see students of their branches here only by name
    s = await get_student_scoped(db, actor, body.student_id, *(("students", "view") if actor.can("students", "view") else ("crm", "edit")))
    await merge_into_student(db, lead, s, actor.id)
    await write_audit(db, actor_id=actor.id, action="lead.link_student", entity="lead", entity_id=lead.id,
                      branch_id=lead.branch_id, ip=actor.ip, after={"student_id": s.id})
    await db.commit()
    return {"student_id": s.id}


@router.get("/student-search")
async def student_search(db: DB, actor: Actor = require("crm", "edit"), q: str = Query(min_length=2, max_length=60)) -> list[dict]:
    """«Существующий ученик» for those who have CRM but not the students section (owner, 15.12.2026): students of
    the actor's branches by name or by the full phone. Name, branch and status only: no contacts, no money."""
    from app.modules.students.scope import student_filter

    cond = icontains(Student.full_name, q)
    phone = normalize_phone(q) if sum(ch.isdigit() for ch in q) >= 10 else None
    if phone:
        cond = cond | (Student.phone == phone) | Student.id.in_(
            select(StudentGuardian.student_id).join(User, User.id == StudentGuardian.user_id).where(User.phone == phone))
    rows = await db.scalars(select(Student).where(cond, Student.archived_at.is_(None), student_filter(actor, "crm", "edit"))
                            .order_by(Student.full_name).limit(10))
    return [{"id": s.id, "full_name": s.full_name, "branch_id": s.branch_id, "status": s.status, "level_id": s.level_id} for s in rows]


@router.post("/leads/{lead_id}/archive", status_code=204)
async def archive_lead(lead_id: int, db: DB, actor: Actor = require("crm", "edit")) -> None:
    """To the «Архив» column (owner, 15.12.2026: the sales department too, it can be brought back). Nothing is deleted."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    if lead.archived_at is not None:
        return
    lead.archived_at = now()
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text="Лид отправлен в архив", actor_id=actor.id, meta={}))
    await write_audit(db, actor_id=actor.id, action="lead.archive", entity="lead", entity_id=lead.id, branch_id=lead.branch_id, ip=actor.ip)
    await db.commit()


class RestoreIn(In):
    stage_id: int | None = None


@router.post("/leads/{lead_id}/restore", response_model=LeadCard)
async def restore_lead(lead_id: int, db: DB, body: RestoreIn | None = None, actor: Actor = require("crm", "edit")) -> LeadCard:
    """Back from «Архив» to work, on its stage or on the one it was dropped on. A lead merged into a student's card,
    or with an open lead of the same phone, stays in the archive."""
    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    if lead.archived_at is None:
        raise conflict("Лид не в архиве")
    if lead.student_id or await db.scalar(select(LeadEvent.id).where(LeadEvent.lead_id == lead.id, LeadEvent.meta.has_key("student_id"),
                                                                       LeadEvent.kind == "note").limit(1)):
        raise conflict("Лид объединён с карточкой ученика")
    if lead.phone and (dup := await find_by_phone(db, lead.phone)) and dup.id != lead.id:
        raise conflict(f"С этим телефоном уже есть лид в работе: #{dup.id} {dup.full_name}")
    lead.archived_at = None
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", text="Лид возвращён из архива", actor_id=actor.id, meta={}))
    if body and body.stage_id and body.stage_id != lead.stage_id:
        st = await db.get(LeadStage, body.stage_id)
        if st is None or st.pipeline_id != lead.pipeline_id or st.archived_at is not None:
            raise bad_request("Этап не из этой воронки")
        if st.is_won or st.is_lost or st.code in ("trial_booked", "trial_done", "paid"):
            raise bad_request(f"Этап «{st.name}» ставится только в карточке лида")
        await crm_svc.move(db, lead, st, actor.id)
    await write_audit(db, actor_id=actor.id, action="lead.restore", entity="lead", entity_id=lead.id, branch_id=lead.branch_id, ip=actor.ip)
    await db.commit()
    return (await _cards(db, actor, [lead]))[0]


class StaffIn(In):
    user_id: int | None = None


@router.post("/leads/{lead_id}/staff", status_code=204)
async def lead_is_staff(lead_id: int, body: StaffIn, db: DB, actor: Actor = require("crm", "edit")) -> None:
    """«Это сотрудник» (owner, 15.12.2026): an employee wrote or called. The lead goes to the archive, its number and
    chats are remembered: they never make a lead again. The chats stay in «Входящие»."""
    from app.models import ExternalContact, NotLead

    lead = await get_lead_scoped(db, actor, lead_id, "edit")
    if lead.student_id:
        raise conflict("По этому лиду уже создана карточка ученика")
    who = None
    if body.user_id:
        who = await db.get(User, body.user_id)
        if who is None or who.kind != UserKind.STAFF:
            raise bad_request("Выберите сотрудника")
    contacts = list(await db.scalars(select(ExternalContact).where(ExternalContact.lead_id == lead.id)))
    for c in contacts:
        c.lead_id = None
        db.add(NotLead(contact_id=c.id, phone=c.phone, user_id=who.id if who else None, name=(who.full_name if who else lead.full_name)[:255],
                       created_by=actor.id))
    if lead.phone and not any(c.phone == lead.phone for c in contacts):
        db.add(NotLead(phone=lead.phone, user_id=who.id if who else None, name=(who.full_name if who else lead.full_name)[:255],
                       created_by=actor.id))
    t = now()
    if lead.archived_at is None:
        lead.archived_at = t
    db.add(LeadEvent(lead_id=lead.id, at=t, kind="note", actor_id=actor.id, meta={"staff": who.id if who else True},
                     text="Это сотрудник" + (f": {who.full_name}" if who else "") + ". Лид в архиве, с этого номера лиды больше не создаются"))
    await write_audit(db, actor_id=actor.id, action="lead.staff", entity="lead", entity_id=lead.id, branch_id=lead.branch_id, ip=actor.ip,
                      after={"user_id": who.id if who else None, "contacts": len(contacts)})
    await db.commit()


@router.get("/not-leads")
async def not_leads(db: DB, actor: Actor = require("crm", "edit")) -> list[dict]:
    """Numbers and chats marked «Это сотрудник»: they make no leads. Removing a row lets them make leads again."""
    from app.models import ExternalContact, NotLead

    rows = (await db.execute(select(NotLead, ExternalContact.channel, ExternalContact.username, User.full_name)
                             .outerjoin(ExternalContact, ExternalContact.id == NotLead.contact_id)
                             .outerjoin(User, User.id == NotLead.created_by).order_by(NotLead.id.desc()).limit(500))).all()
    return [{"id": n.id, "name": n.name, "phone": n.phone, "channel": ch, "username": un, "by": by,
             "created_at": n.created_at} for n, ch, un, by in rows]


@router.delete("/not-leads/{row_id}", status_code=204)
async def delete_not_lead(row_id: int, db: DB, actor: Actor = require("crm", "edit")) -> None:
    from app.models import NotLead

    n = await db.get(NotLead, row_id)
    if n is None:
        raise not_found("Номер")
    await write_audit(db, actor_id=actor.id, action="lead.staff_remove", entity="crm_not_lead", entity_id=n.id, ip=actor.ip,
                      before={"phone": n.phone, "contact_id": n.contact_id, "name": n.name})
    await db.delete(n)
    await db.commit()


class StageAccessIn(In):
    user_id: int
    stage_id: int
    level: str = Field(pattern="^(edit|own|view|none)$")


@router.get("/stage-access")
async def stage_access(db: DB, actor: Actor = require("roles", "manage")) -> dict:
    """The table «сотрудник × этап воронки». A cell narrows what the role gives: edit (as the role says), view, none."""
    stages = list(await db.scalars(select(LeadStage).join(Pipeline, Pipeline.id == LeadStage.pipeline_id)
                                   .where(LeadStage.archived_at.is_(None), Pipeline.code == "main").order_by(LeadStage.order)))
    rows = (await db.execute(
        select(User.id, User.full_name, Role.name, RolePermission.module, RolePermission.action)
        .join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .where(User.kind == UserKind.STAFF, User.is_active.is_(True), User.archived_at.is_(None), Role.archived_at.is_(None),
               ((RolePermission.module == "crm") & RolePermission.action.in_(("view", "edit")))
               | ((RolePermission.module == "roles") & (RolePermission.action == "manage")))
        .order_by(User.full_name))).all()
    users: dict[int, dict] = {}
    for uid, name, role, module, action in rows:
        u = users.setdefault(uid, {"id": uid, "full_name": name, "roles": [], "view": False, "edit": False, "admin": False})
        if role not in u["roles"]:
            u["roles"].append(role)
        u["admin" if module == "roles" else action] = True
    cells = {f"{uid}:{sid}": level for uid, sid, level in await db.execute(
        select(LeadStageAccess.user_id, LeadStageAccess.stage_id, LeadStageAccess.level))}
    return {"stages": [{"id": s.id, "name": s.name, "code": s.code} for s in stages],
            "users": [{"id": u["id"], "full_name": u["full_name"], "roles": u["roles"], "can_edit": u["edit"], "locked": u["admin"]}
                      for u in users.values() if u["view"]],
            "cells": cells}


@router.put("/stage-access", status_code=204)
async def set_stage_access(body: StageAccessIn, db: DB, actor: Actor = require("roles", "manage")) -> None:
    user, stage = await db.get(User, body.user_id), await db.get(LeadStage, body.stage_id)
    if user is None or user.kind != UserKind.STAFF or stage is None:
        raise not_found("Сотрудник или этап")
    row = await db.scalar(select(LeadStageAccess).where(LeadStageAccess.user_id == user.id, LeadStageAccess.stage_id == stage.id))
    before = row.level if row else "edit"
    if body.level == "edit":
        if row:
            await db.delete(row)
    elif row:
        row.level = body.level
    else:
        db.add(LeadStageAccess(user_id=user.id, stage_id=stage.id, level=body.level))
    await write_audit(db, actor_id=actor.id, action="crm.stage_access", entity="user", entity_id=user.id, ip=actor.ip,
                      before={"stage": stage.name, "level": before}, after={"stage": stage.name, "level": body.level})
    await db.commit()


@router.get("/analytics")
async def analytics(db: DB, actor: Actor = require("crm", "view"), date_from: date | None = None, date_to: date | None = None,
                    branch_id: int | None = None, manager_id: int | None = None, source: str | None = None) -> dict:
    """ТЗ 9.4: conversion by stage, source, manager and branch. A lead belongs to its responsible manager (or, with none, to
    who brought it in); every stage of the main funnel shows how many leads of the period passed through it."""
    d1 = date_from or (today() - timedelta(days=30))
    d2 = date_to or today()
    start, end = local_range(d1, d2)
    q = select(Lead).where(lead_filter(actor), crm_svc.not_return(), Lead.created_at >= start, Lead.created_at < end)
    if branch_id:
        q = q.where(Lead.branch_id == branch_id)
    if source:
        q = q.where(Lead.source == source)
    every = list(await db.scalars(q))
    who = lambda x: x.assignee_id or x.owner_id  # noqa: E731
    leads = [x for x in every if who(x) == manager_id] if manager_id else every
    stages = {s.id: s for s in await db.scalars(select(LeadStage))}
    events = list(await db.scalars(select(LeadEvent).where(LeadEvent.lead_id.in_([x.id for x in every]), LeadEvent.kind == "stage")))
    # the stage a lead stands on counts as reached too (imported and seeded leads have no stage events)
    reached: dict[int, set[str]] = {x.id: {stages[x.stage_id].code} for x in every if x.stage_id in stages}
    passed: dict[int, set[int]] = {x.id: {x.stage_id} for x in every}
    for e in events:
        st = stages.get((e.meta or {}).get("to"))
        if st:
            reached.setdefault(e.lead_id, set()).add(st.code)
        passed[e.lead_id].update(i for i in ((e.meta or {}).get("from"), (e.meta or {}).get("to")) if i in stages)
    main = await db.scalar(select(Pipeline).where(Pipeline.code == "main"))
    main_stages = sorted((s for s in stages.values() if main and s.pipeline_id == main.id and s.archived_at is None), key=lambda s: s.order)
    first = main_stages[0].id if main_stages else None

    def by_stage(subset: list[Lead]) -> list[int]:
        """Leads that were on each stage of the main funnel; every lead of the funnel began on the first one."""
        ids = {s.id for s in main_stages}
        return [sum(1 for x in subset if s.id in passed[x.id] or (s.id == first and passed[x.id] & ids)) for s in main_stages]
    order = ["new", "contacted", "trial_booked", "trial_done", "paid"]

    def funnel(subset: list[Lead]) -> dict:
        res = {}
        for i, code in enumerate(order):
            res[code] = sum(1 for x in subset if i == 0 or code in reached.get(x.id, set())
                            or any(c in reached.get(x.id, set()) for c in order[i + 1:]))
        res["lost"] = sum(1 for x in subset if stages.get(x.stage_id) and stages[x.stage_id].is_lost)
        res["conversion"] = round(100 * res["paid"] / len(subset), 1) if subset else 0.0
        return res

    def group_by(key) -> dict:
        g: dict = {}
        for x in leads:
            g.setdefault(key(x), []).append(x)
        return {str(k): funnel(v) for k, v in g.items()}

    reasons: dict[str, int] = {}
    kinds: dict[str, int] = {k: 0 for k in crm_svc.LOST_KINDS}
    for x in leads:
        if x.lost_reason:
            reasons[x.lost_reason] = reasons.get(x.lost_reason, 0) + 1
        if x.stage_id in stages and stages[x.stage_id].is_lost:
            kinds[x.lost_kind if x.lost_kind in kinds else "other"] += 1
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({who(x) for x in every if who(x)})))).all())
    mine: dict = {}
    for x in every:
        mine.setdefault(who(x), []).append(x)
    return {"period": [d1, d2], "total": funnel(leads), "by_source": group_by(lambda x: x.source),
            "stages": [{"id": s.id, "code": s.code, "name": s.name, "color": s.color, "is_won": s.is_won, "is_lost": s.is_lost} for s in main_stages],
            "stage_counts": by_stage(leads),
            "managers": sorted(({"user_id": k, "name": names.get(k), "total": len(v), "counts": by_stage(v)} for k, v in mine.items()),
                               key=lambda r: -r["total"]),
            "by_owner": [{"user_id": int(k) if k != "None" else None, "name": names.get(int(k)) if k != "None" else None, **v}
                         for k, v in group_by(who).items()],
            "by_branch": group_by(lambda x: x.branch_id), "lost_reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
            "lost_kinds": [{"code": k, "name": crm_svc.LOST_KINDS[k], "count": n} for k, n in kinds.items()]}


# ---- «Откуда узнал»: lead sources, edited on the Справочники page ----
# Built-in codes stay valid forever (the inbox, QR test, import and the «Возврат» funnel set them);
# they can be renamed or hidden from pickers. Own sources get codes s1, s2… Stored in settings["lead_sources"].
BUILTIN_SOURCES = {
    LeadSource.INSTAGRAM: "Instagram", LeadSource.WHATSAPP: "WhatsApp", LeadSource.QR: "QR-тест", LeadSource.SITE: "Сайт",
    LeadSource.REFERRAL: "Рекомендация", LeadSource.WALK_IN: "Пришёл сам", LeadSource.SALES: "Звонок / офис",
    LeadSource.RETURN: "Возврат", LeadSource.IMPORT: "Импорт из таблицы", LeadSource.CALL: "Звонок (Binotel)",
}
# Set by the system itself: renamable, never hidden from lists.
SYSTEM_SOURCES = {LeadSource.INSTAGRAM, LeadSource.WHATSAPP, LeadSource.QR, LeadSource.RETURN, LeadSource.IMPORT, LeadSource.CALL}
SOURCES_KEY = "lead_sources"


class SourceOut(BaseModel):
    code: str
    name: str
    system: bool = False
    builtin: bool = False
    hidden: bool = False


class SourceIn(In):
    name: str = Field(min_length=2, max_length=60)


async def _source_rows(db) -> tuple[list[dict], "Setting | None"]:
    from app.models import Setting

    row = await db.scalar(select(Setting).where(Setting.key == SOURCES_KEY))
    import copy

    # A deep copy: editing in place would make the JSON column look unchanged and nothing would be saved.
    return (copy.deepcopy(list((row.value or {}).get("v") or [])) if row else []), row


async def list_sources(db) -> list[SourceOut]:
    stored, _ = await _source_rows(db)
    by = {x["code"]: x for x in stored if isinstance(x, dict) and x.get("code")}
    out = [SourceOut(code=c, name=by.get(c, {}).get("name") or n, system=c in SYSTEM_SOURCES, builtin=True,
                     hidden=bool(by.get(c, {}).get("hidden")) and c not in SYSTEM_SOURCES)
           for c, n in BUILTIN_SOURCES.items()]
    out += [SourceOut(code=c, name=x.get("name") or c, hidden=bool(x.get("hidden"))) for c, x in by.items() if c not in BUILTIN_SOURCES]
    return out


async def valid_source(db, code: str) -> bool:
    return code in LeadSource.ALL or any(s.code == code for s in await list_sources(db))


async def _save_sources(db, actor: Actor, rows: list[dict], note: str) -> None:
    from app.models import Setting

    _, row = await _source_rows(db)
    if row is None:
        row = Setting(key=SOURCES_KEY, value={"v": rows}, updated_by=actor.id)
        db.add(row)
    else:
        row.value, row.updated_by = {"v": rows}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="lead_source." + note, entity="setting", entity_id=row.id, ip=actor.ip,
                      after={"v": rows})
    await db.commit()


@router.get("/sources", response_model=list[SourceOut])
async def get_sources(db: DB, actor: Actor = require_staff()) -> list[SourceOut]:
    return await list_sources(db)


@router.post("/sources", response_model=SourceOut, status_code=201)
async def add_source(body: SourceIn, db: DB, actor: Actor = require("settings", "edit")) -> SourceOut:
    name = body.name.strip()
    if any(s.name.lower() == name.lower() and not s.hidden for s in await list_sources(db)):
        raise bad_request("Такой источник уже есть")
    stored, _ = await _source_rows(db)
    n = 1 + max([int(x["code"][1:]) for x in stored if str(x.get("code", "")).startswith("s") and x["code"][1:].isdigit()] or [0])
    stored.append({"code": f"s{n}", "name": name})
    await _save_sources(db, actor, stored, "create")
    return SourceOut(code=f"s{n}", name=name)


async def _update_source(db, actor: Actor, code: str, **changes) -> None:
    if not any(s.code == code for s in await list_sources(db)):
        raise not_found("Источник")
    stored, _ = await _source_rows(db)
    for x in stored:
        if x.get("code") == code:
            x.update(changes)
            break
    else:
        stored.append({"code": code, **changes})
    await _save_sources(db, actor, stored, "update")


@router.patch("/sources/{code}", response_model=SourceOut)
async def rename_source(code: str, body: SourceIn, db: DB, actor: Actor = require("settings", "edit")) -> SourceOut:
    await _update_source(db, actor, code, name=body.name.strip())
    return next(s for s in await list_sources(db) if s.code == code)


@router.post("/sources/{code}/archive", status_code=204)
async def archive_source(code: str, db: DB, actor: Actor = require("settings", "edit")) -> None:
    """Hidden from pickers; leads that already have it keep it and still show its name."""
    if code in SYSTEM_SOURCES:
        raise bad_request("Этот источник система ставит сама, его можно только переименовать")
    await _update_source(db, actor, code, hidden=True)


# ---- «Шаблоны таргета»: an ad's ready first message makes the lead's source «Таргет» (owner, 21.12.2026) ----
class TargetIn(In):
    source: str | None = Field(default=None, max_length=16)
    phrases: list[str] = Field(default_factory=list, max_length=50)


@router.get("/target")
async def get_target(db: DB, actor: Actor = require_staff()) -> dict:
    from app.services import target

    cfg = await target.stored(db)
    code, _ = await target.config(db)
    return {"source": code, "phrases": cfg["phrases"]}


@router.put("/target")
async def put_target(body: TargetIn, db: DB, actor: Actor = require("settings", "edit")) -> dict:
    from app.models import Setting
    from app.services import target

    sources = await list_sources(db)
    if body.source and not any(s.code == body.source and not s.hidden for s in sources):
        raise bad_request("Нет такого источника")
    phrases: list[str] = []
    for p in body.phrases:
        p = " ".join(p.split())[:200]
        if len(target.norm(p)) < 5:
            if p:
                raise bad_request(f"Слишком короткая фраза: {p}")
            continue
        if target.norm(p) not in {target.norm(x) for x in phrases}:
            phrases.append(p)
    value = {"source": body.source, "phrases": phrases}
    row = await db.scalar(select(Setting).where(Setting.key == target.KEY))
    if row is None:
        row = Setting(key=target.KEY, value={"v": value}, updated_by=actor.id)
        db.add(row)
    else:
        row.value, row.updated_by = {"v": value}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="lead_target.update", entity="setting", entity_id=row.id, ip=actor.ip,
                      after={"v": value})
    await db.commit()
    return await get_target(db, actor)


@router.get("/ad-campaigns")
async def ad_campaign_list(db: DB, actor: Actor = require("crm", "view")) -> list[dict]:
    """The lead card's «Рекламная кампания»: Meta's campaigns, the running ones first (ТЗ таргетолога, 20.12.2026)."""
    from app.services.ad_campaigns import campaigns, idle

    return [{"id": c["id"], "name": c["name"], "branch_id": c["branch_id"], "code": c["code"], "idle": idle(c)}
            for c in sorted(await campaigns(db), key=lambda c: idle(c))]
