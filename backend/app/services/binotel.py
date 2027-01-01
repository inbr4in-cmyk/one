"""Binotel telephony → CRM (owner, 28.11.2026): an incoming call from an unknown number becomes a lead, a call from
a known one goes into the history of that lead. Calls are read from Binotel's REST API every minute; nothing is ever
changed on Binotel's side.

Owner, 30.11.2026: outgoing calls are read too. They are listed and written into the history of the lead they went
to; a call the school made to a number nobody knows makes no lead."""
import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import normalize_phone
from app.models import Lead, LeadEvent, PhoneCall, Role, Task, TaskAssignee, User
from app.models.identity import UserRole
from app.models.work import TaskStatus
from app.models.crm import LeadSource
from app.modules.crm import service as crm_service
from app.services import crm as crm_svc
from app.services.clock import local, now
from app.services.messaging import notify_user

log = logging.getLogger("binotel")
HOST = "https://api.binotel.com/api/4.0/"
LIVE = {"ONLINE", "CALLING", "RINGING", "DIALING"}  # the call is still going on: taken on a later reading, with its final state
async def names(db: AsyncSession) -> dict[str, str]:
    """Setting «phone_names»: «901=Сымбат, Менеджер=Сымбат» → who is shown for an internal number or a telephony name."""
    from app.services.values import setting

    out = {}
    for part in str(await setting(db, "phone_names") or "").replace("\n", ",").replace(";", ",").split(","):
        key, _, name = part.partition("=")
        if key.strip() and name.strip():
            out[key.strip().lower()] = name.strip()[:64]
    return out


def who(known: dict[str, str], employee: str | None, internal: str | None) -> str | None:
    return known.get((internal or "").strip().lower()) or known.get((employee or "").strip().lower()) or employee


ANSWERED = {"ANSWER", "TRANSFER", "VM-SUCCESS"}
PAUSE = 5


def ready() -> bool:
    s = get_settings()
    return bool(s.binotel_key and s.binotel_secret)


async def request(path: str, body: dict) -> dict:
    """Raises RuntimeError with Binotel's own words on a refusal (never with the key)."""
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(HOST + path, json={**body, "key": s.binotel_key, "secret": s.binotel_secret})
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise RuntimeError(f"Binotel не ответил: {type(e).__name__}") from None
    if r.status_code >= 400 or not isinstance(data, dict) or data.get("status") != "success":
        raise RuntimeError(str((data.get("message") if isinstance(data, dict) else None) or f"HTTP {r.status_code}")[:300])
    return data


def _rows(data: dict) -> list[dict]:
    details = data.get("callDetails") or {}
    rows = details.values() if isinstance(details, dict) else details
    return [x for x in rows if isinstance(x, dict)]


async def incoming_since(ts: int) -> list[dict]:
    return _rows(await request("stats/all-incoming-calls-since.json", {"timestamp": ts}))


async def outgoing_since(ts: int) -> list[dict]:
    return _rows(await request("stats/all-outgoing-calls-since.json", {"timestamp": ts}))


def _int(v) -> int:
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return 0


def _sub(row: dict, key: str, field: str) -> str | None:
    v = row.get(key)
    v = v.get(field) if isinstance(v, dict) else None
    return str(v).strip()[:255] or None if v not in (None, "") else None


def _internal(raw) -> str | None:
    """An extension like «901»; Binotel sometimes puts the IVR greeting there, which is no extension."""
    v = str(raw or "").strip()
    return v if v and len(v) <= 16 and v.replace("+", "").isdigit() else None


def _phone(raw) -> str:
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return normalize_phone(digits) if 10 <= len(digits) <= 15 else ""


def _mmss(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}"


async def callback(db: AsyncSession, lead: Lead, at: datetime) -> Task | None:
    """Owner, 28.11.2026: a missed call → a task «Перезвонить»; whoever calls back closes it. One open task per lead
    and per phone number: more missed calls add a line to it. Owner, 11.12.2026: no doubles — the task goes to the
    lead's own manager alone (before, every manager of the branch got the same task in his list)."""
    same = [lead.id]
    if lead.phone:
        same = list(await db.scalars(select(Lead.id).where(Lead.phone == lead.phone))) or same
    old = await db.scalar(select(Task).where(Task.auto_kind == "callback", Task.link_type == "lead", Task.link_id.in_(same),
                                             Task.status.in_(crm_svc.OPEN_TASKS), Task.archived_at.is_(None)).order_by(Task.id).limit(1))
    if old is not None:
        line = f"Ещё один пропущенный звонок {local(at):%d.%m в %H:%M}."
        if line not in (old.description or ""):
            old.description = f"{old.description or ''}\n{line}".strip()[:2000]
        return None
    owners = set(await db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
                                  .where(Role.code == "owner", User.is_active.is_(True), User.archived_at.is_(None)).order_by(User.id)))
    mine = await db.get(User, lead.assignee_id) if lead.assignee_id else None
    if mine is not None and mine.is_active and mine.archived_at is None:
        who = [mine.id]
    else:
        turn = await crm_service.next_manager(db, lead.branch_id)
        who = [turn] if turn else sorted(set(await crm_service.crm_people(db, lead.branch_id, "crm")))
        # Owner, 04.12.2026: the administrator is not given the managers' «Перезвонить» (only when there is nobody else)
        who = [u for u in who if u not in owners] or who
    creator = min(owners) if owners else (who[0] if who else None)
    if not who or creator is None:
        return None
    t = Task(title=f"Перезвонить: {lead.full_name}"[:255], description=f"Пропущенный звонок {local(at):%d.%m в %H:%M}, номер {lead.phone}.",
             creator_id=creator, branch_id=lead.branch_id, priority="high", due_at=now() + timedelta(hours=1),
             status=TaskStatus.NEW, link_type="lead", link_id=lead.id, auto_kind="callback")
    db.add(t)
    await db.flush()
    for uid in who:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", f"Новая задача: {t.title}", link=f"/tasks/{t.id}")
    return t


async def take(db: AsyncSession, row: dict) -> PhoneCall | None:
    """One finished call. None when it is not for us yet (still going on, no id, already taken)."""
    ext = str(row.get("generalCallID") or "").strip()[:64]
    disposition = str(row.get("disposition") or "").strip().upper()[:32]
    if not ext or disposition in LIVE:
        return None
    incoming = str(row.get("callType", "0")) != "1"
    if await db.scalar(select(PhoneCall.id).where(PhoneCall.external_id == ext)):
        return None
    started = datetime.fromtimestamp(_int(row.get("startTime")), UTC) if _int(row.get("startTime")) else now()
    call = PhoneCall(external_id=ext, started_at=started, incoming=incoming, phone=_phone(row.get("externalNumber")),
                     line=_sub(row, "pbxNumberData", "number"), internal=_internal(row.get("internalNumber")),
                     employee=_sub(row, "employeeData", "name"), disposition=disposition, answered=disposition in ANSWERED,
                     waitsec=_int(row.get("waitsec")), billsec=_int(row.get("billsec")))
    db.add(call)
    if not call.phone:
        await db.flush()  # a hidden number: kept in the list of calls, nobody to make a lead of
        return call
    # one caller at a time: a call and a message from the same number never make two leads
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext("lead-phone:" + call.phone))))
    student = await crm_service.find_client_by_phone(db, call.phone)
    if student is not None:
        call.student_id = student.id
        await db.flush()
        return call
    lead = await crm_service.find_by_phone(db, call.phone)
    if not incoming:
        if lead is None:  # the school rang a number nobody knows: listed, no lead
            await db.flush()
            return call
        person = who(await names(db), call.employee, call.internal)
        by = f", звонил(а) {person}" if person else ""
        db.add(LeadEvent(lead_id=lead.id, at=started, kind="call" if call.answered else "note", actor_id=None,
                         text=f"Исходящий звонок: разговор {_mmss(call.billsec)}{by}" if call.answered else f"Исходящий звонок: не дозвонились{by}",
                         meta={"binotel": ext, "incoming": False, "billsec": call.billsec, "missed": False}))
        lead.last_activity_at = now()
        call.lead_id = lead.id
        if call.answered:
            await crm_svc.close_callbacks(db, lead.id)  # the client was reached
        await db.flush()
        return call
    person = who(await names(db), call.employee, call.internal)
    text = (f"Входящий звонок: разговор {_mmss(call.billsec)}" + (f", принял(а) {person}" if person else "")
            if call.answered else "Пропущенный звонок")
    fresh = lead is None
    if fresh and await crm_service.not_a_lead(db, call.phone):
        await db.flush()  # an employee's number: the call is listed, no lead
        return call
    if fresh:
        lead = await crm_service.create_lead(db, full_name=_sub(row, "customerData", "name") or f"Звонок {call.phone}", phone=call.phone,
                                             branch_id=None, source=LeadSource.CALL, owner_id=None)
    # No "result" in meta: a call the telephony reports is not the manager's own note about his work. A missed call is
    # a plain note, so the dashboard does not count it as a contact with the client.
    db.add(LeadEvent(lead_id=lead.id, at=started, kind="call" if call.answered else "note", text=text, actor_id=None,
                     meta={"binotel": ext, "incoming": True, "billsec": call.billsec, "missed": not call.answered}))
    lead.last_activity_at = now()
    call.lead_id = lead.id
    if not fresh and not call.answered and (lead.assignee_id or lead.owner_id):
        await crm_svc.alert(db, lead.assignee_id or lead.owner_id, "lead", f"Пропущенный звонок: {lead.full_name}",
                            body="Перезвоните клиенту.", link=f"/crm/leads/{lead.id}")
    if call.answered:
        await crm_svc.close_callbacks(db, lead.id)  # the client got through: nobody has to call back
    else:
        await callback(db, lead, started)
    await db.flush()
    return call


async def sync(db: AsyncSession) -> dict:
    """Calls since the last one we know (two hours of overlap for long calls); the very first reading takes only the
    last ten minutes, so the history of the telephony does not flood the CRM with leads."""
    if not ready():
        return {"ok": False, "reason": "not configured"}
    last = await db.scalar(select(func.max(PhoneCall.started_at)))
    since = max(last - timedelta(hours=2), now() - timedelta(days=2)) if last else now() - timedelta(minutes=10)
    rows = await incoming_since(int(since.timestamp()))
    try:
        await asyncio.sleep(PAUSE)  # Binotel refuses requests that come one right after another
        rows += [{**r, "callType": "1"} for r in await outgoing_since(int(since.timestamp()))]
    except RuntimeError as e:  # the incoming calls are still taken
        log.warning("Binotel outgoing calls: %s", e)
    taken = leads = 0
    for row in sorted(rows, key=lambda r: _int(r.get("startTime"))):
        before = await db.scalar(select(func.count()).select_from(Lead))
        call = await take(db, row)
        if call is not None:
            taken += 1
            leads += (await db.scalar(select(func.count()).select_from(Lead))) - before
            await db.commit()
    return {"ok": True, "read": len(rows), "taken": taken, "leads": leads}


RECORD_HOSTS = (".amazonaws.com", ".binotel.com", ".binotel.ua")
RECORD_MAX = 60 * 1024 * 1024


async def record(external_id: str) -> tuple[bytes, str]:
    """The recording of a call (owner, 17.12.2026): Binotel gives a link to the file for 15 minutes
    (stats/call-record); the file is fetched here and handed to the page, so the link never leaves the server."""
    from urllib.parse import urlparse

    data = await request("stats/call-record.json", {"generalCallID": external_id})
    url = data.get("url") or next((v for v in data.values() if isinstance(v, str) and v.startswith("https://")), None)
    host = urlparse(url or "").hostname or ""
    if not url or not url.startswith("https://") or not host.endswith(RECORD_HOSTS):
        raise RuntimeError("Записи разговора нет")
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=False) as client:
            async with client.stream("GET", url) as r:
                if r.status_code != 200:
                    raise RuntimeError("Запись разговора недоступна")
                out = bytearray()
                async for chunk in r.aiter_bytes():
                    out += chunk
                    if len(out) > RECORD_MAX:
                        raise RuntimeError("Запись слишком большая")
                kind = r.headers.get("content-type", "audio/mpeg").split(";")[0]
    except httpx.HTTPError as e:  # a network failure is a plain message on the page, never a server error
        raise RuntimeError(f"Запись не загрузилась: {type(e).__name__}") from None
    return bytes(out), kind if kind.startswith("audio/") else "audio/mpeg"
