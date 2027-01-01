"""Meta Conversions API (owner, 24.12.2026): the programme tells Meta what became of a client, so the ads learn to find
people who come and pay, not only people who write.

Events, each sent once per lead (the purchase once per first payment):
  Lead           — a new lead;
  Schedule       — the lead was booked for a trial («Записан на пробный»);
  TrialAttended  — the lead came to the trial («Пришёл на пробный»), a custom event;
  Purchase       — the first paid course payment of the lead's student, value in KZT.

What goes to Meta: the phone numbers and the first/last name, SHA-256 hashed as Meta requires, the country, a hashed id
of the lead; for a client from Instagram Direct also the Instagram ids of the chat (so Meta links it to the ad). Nothing
else: no sums but the purchase, no notes, no student data. The owner enters the dataset (pixel) id and the token in
Настройки; the token is kept encrypted and never shown back. Events wait in capi_events and go out from the jobs loop;
a failed one is tried again up to 5 times, Meta takes events up to 7 days old."""
import base64
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import CapiEvent, ExternalContact, Lead, LeadEvent, LeadStage, Payment, Setting
from app.services.clock import now

log = logging.getLogger("capi")

CFG_ROW = "capi"
TOKEN_ROW = "capi_token"
DEFAULT = {"enabled": False, "dataset_id": "", "test_code": "", "since": None}
KINDS = ("lead", "trial_booked", "trial_done", "purchase")
NAMES = {"lead": "Lead", "trial_booked": "Schedule", "trial_done": "TrialAttended", "purchase": "Purchase"}
MAX_TRIES = 5
BACKFILL_DAYS = 6  # on the first switch-on the last days go too: Meta takes events up to 7 days old
MAX_AGE = timedelta(days=7)


def _fernet():
    from cryptography.fernet import Fernet

    s = get_settings()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"capi-token:{s.jwt_secret}".encode()).digest()))


async def _row(db: AsyncSession, key: str) -> Setting | None:
    return await db.scalar(select(Setting).where(Setting.key == key))


async def config(db: AsyncSession) -> dict:
    row = await _row(db, CFG_ROW)
    v = (row.value or {}).get("v") if row else None
    return {**DEFAULT, **(v if isinstance(v, dict) else {})}


async def save_config(db: AsyncSession, cfg: dict, actor_id: int | None) -> dict:
    old = await config(db)
    new = {**old, **cfg}
    if new["enabled"] and not old.get("since"):
        new["since"] = (now() - timedelta(days=BACKFILL_DAYS)).isoformat()
    row = await _row(db, CFG_ROW)
    if row is None:
        db.add(Setting(key=CFG_ROW, value={"v": new}, updated_by=actor_id))
    else:
        row.value, row.updated_by = {"v": new}, actor_id
    return new


async def token(db: AsyncSession) -> str:
    row = await _row(db, TOKEN_ROW)
    sealed = (row.value or {}).get("v") if row else None
    if isinstance(sealed, str) and sealed:
        try:
            return _fernet().decrypt(sealed.encode()).decode()
        except Exception:
            return ""
    return ""


async def set_token(db: AsyncSession, tok: str | None, actor_id: int) -> None:
    row = await _row(db, TOKEN_ROW)
    value = {"v": _fernet().encrypt(tok.encode()).decode() if tok else "", "tail": tok[-4:] if tok else ""}
    if row is None:
        db.add(Setting(key=TOKEN_ROW, value=value, updated_by=actor_id))
    else:
        row.value, row.updated_by = value, actor_id


async def token_info(db: AsyncSession) -> dict:
    row = await _row(db, TOKEN_ROW)
    v = row.value if row else {}
    return {"set": bool(v and v.get("v")), "tail": (v or {}).get("tail") or ""}


# ---------- hashing (Meta's rules: trim, lower case, phone = digits with the country code) ----------
def sha(v: str) -> str:
    return hashlib.sha256(v.strip().lower().encode()).hexdigest()


def norm_phone(p: str | None) -> str | None:
    d = re.sub(r"\D", "", p or "")
    if len(d) == 11 and d[0] == "8":
        d = "7" + d[1:]
    elif len(d) == 10:
        d = "7" + d
    return d if 10 <= len(d) <= 15 else None


def user_data(lead: Lead, ig: ExternalContact | None, wa_phone: str | None = None) -> dict:
    phones = []
    for p in (lead.phone, lead.parent_phone, wa_phone):
        n = norm_phone(p)
        if n and sha(n) not in phones:
            phones.append(sha(n))
    u: dict = {"country": [sha("kz")], "external_id": [sha(f"oe-lead-{lead.id}")]}
    if phones:
        u["ph"] = phones
    parts = [x for x in re.split(r"\s+", (lead.full_name or "").strip()) if x and x.lower() != "без"]
    if parts and (lead.full_name or "").strip().lower() not in ("без имени", ""):
        # in the school's cards the surname often comes first; Meta matches either way when both are given
        u["fn"] = [sha(parts[-1] if len(parts) > 1 else parts[0])]
        if len(parts) > 1:
            u["ln"] = [sha(parts[0])]
    if ig is not None:
        s = get_settings()
        if s.ig_page_id:
            u["ig_account_id"] = s.ig_page_id
        u["ig_sid"] = ig.external_id
    return u


def event(row: CapiEvent, lead: Lead, ig: ExternalContact | None, wa_phone: str | None = None) -> dict:
    ev: dict = {"event_name": NAMES[row.kind], "event_time": int(row.event_time.timestamp()),
                "event_id": f"oe-{row.kind}-{row.ref_id}", "user_data": user_data(lead, ig, wa_phone),
                "custom_data": {"lead_event_source": "One English", "event_source": "crm"}}
    if ig is not None and get_settings().ig_page_id:
        ev["action_source"] = "business_messaging"
        ev["messaging_channel"] = "instagram"
    else:
        ev["action_source"] = "system_generated"
    if row.kind == "purchase":
        ev["custom_data"].update(value=int(row.value or 0), currency="KZT")
    return ev


# ---------- what to send ----------
async def collect(db: AsyncSession, cfg: dict | None = None) -> int:
    """New rows for leads, trial bookings, trial visits and first payments since the switch-on (never older than Meta
    takes). A row already there is never added again."""
    cfg = cfg or await config(db)
    if not cfg.get("enabled") or not cfg.get("since"):
        return 0
    since = max(datetime.fromisoformat(cfg["since"]), now() - MAX_AGE + timedelta(hours=1))
    rows: list[dict] = []
    for lid, at in await db.execute(select(Lead.id, Lead.created_at).where(Lead.created_at >= since, Lead.source != "import")):
        rows.append({"kind": "lead", "ref_id": lid, "lead_id": lid, "event_time": at, "value": 0})
    stages = {sid: code for sid, code in await db.execute(
        select(LeadStage.id, LeadStage.code).where(LeadStage.code.in_(("trial_booked", "trial_done"))))}
    if stages:
        q = (select(LeadEvent.lead_id, LeadEvent.at, LeadEvent.meta["to"].astext)
             .where(LeadEvent.kind == "stage", LeadEvent.at >= since,
                    LeadEvent.meta["to"].astext.in_([str(s) for s in stages])).order_by(LeadEvent.at))
        for lid, at, to in await db.execute(q):
            code = stages.get(int(to)) if str(to).isdigit() else None
            if code:
                rows.append({"kind": code, "ref_id": lid, "lead_id": lid, "event_time": at, "value": 0})
    q = (select(Payment.id, Payment.paid_at, Payment.amount, Lead.id)
         .join(Lead, Lead.student_id == Payment.student_id)
         .where(Payment.is_first.is_(True), Payment.category == "course", Payment.amount > 0,
                or_(Payment.source.is_(None), Payment.source != "import"), Payment.created_at >= since))
    seen: set[int] = set()
    for pid, paid_at, amount, lid in await db.execute(q):
        if pid in seen:
            continue
        seen.add(pid)
        rows.append({"kind": "purchase", "ref_id": pid, "lead_id": lid, "event_time": max(paid_at, now() - MAX_AGE + timedelta(hours=1)),
                     "value": int(amount)})
    if not rows:
        return 0
    res = await db.execute(insert(CapiEvent).values(rows).on_conflict_do_nothing(index_elements=["kind", "ref_id"])
                           .returning(CapiEvent.id))
    return len(res.all())


async def _post(dataset: str, tok: str, events: list[dict], test_code: str | None) -> tuple[bool, str]:
    s = get_settings()
    form = {"data": json.dumps(events), "access_token": tok}
    if test_code:
        form["test_event_code"] = test_code
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(f"https://graph.facebook.com/{s.meta_graph_version}/{dataset}/events", data=form)
        body = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as e:
        return False, f"Сеть: {type(e).__name__}"
    if r.status_code == 200 and isinstance(body, dict) and body.get("events_received"):
        return True, ""
    err = (body.get("error") or {}) if isinstance(body, dict) else {}
    msg = str(err.get("error_user_msg") or err.get("message") or f"HTTP {r.status_code}")
    return False, msg.replace(tok, "***")[:500]


async def send(db: AsyncSession, limit: int = 40) -> dict:
    cfg = await config(db)
    out = {"sent": 0, "errors": 0}
    if not cfg.get("enabled") or not cfg.get("dataset_id"):
        return out
    tok = await token(db)
    if not tok:
        return out
    rows = list(await db.scalars(select(CapiEvent).where(
        or_(CapiEvent.status == "pending",
            and_(CapiEvent.status == "error", CapiEvent.updated_at < now() - timedelta(minutes=15))),
        CapiEvent.tries < MAX_TRIES,
        CapiEvent.event_time > now() - MAX_AGE).order_by(CapiEvent.id).limit(limit)))
    for row in rows:
        lead = await db.get(Lead, row.lead_id) if row.lead_id else None
        if lead is None:
            row.status, row.tries, row.error = "error", MAX_TRIES, "Лид не найден"
            continue
        contacts = list(await db.scalars(select(ExternalContact).where(ExternalContact.lead_id == lead.id)))
        ig = next((c for c in contacts if c.channel == "instagram"), None)
        wa = next((c.phone or (c.external_id if re.fullmatch(r"\d{10,15}(@s\.whatsapp\.net)?", c.external_id) else None)
                   for c in contacts if c.channel == "whatsapp"), None)
        ok, err = await _post(cfg["dataset_id"], tok, [event(row, lead, ig, wa)], None)
        if not ok and ig is not None:
            # the dataset is not linked to the Instagram account: the same event by phone and name only
            ok, err2 = await _post(cfg["dataset_id"], tok, [event(row, lead, None, wa)], None)
            err = err if ok else err2
        row.tries += 1
        if ok:
            row.status, row.error, row.sent_at = "sent", None, now()
            out["sent"] += 1
        else:
            row.status, row.error = "error", err
            out["errors"] += 1
            log.warning("capi %s %s: %s", row.kind, row.ref_id, err)
    return out


async def tick(db: AsyncSession) -> dict:
    cfg = await config(db)
    if not cfg.get("enabled"):
        return {}
    added = await collect(db, cfg)
    await db.flush()
    out = await send(db)
    return {"added": added, **out}


async def check(db: AsyncSession) -> tuple[bool, str]:
    """«Проверить»: one test event; with the test code it is seen in Events Manager → «Тестовые события»."""
    cfg = await config(db)
    tok = await token(db)
    if not cfg.get("dataset_id") or not tok:
        return False, "Введите ID набора данных и токен"
    ev = {"event_name": "Lead", "event_time": int(now().timestamp()), "event_id": f"oe-check-{int(now().timestamp())}",
          "action_source": "system_generated", "user_data": {"country": [sha("kz")], "external_id": [sha("oe-check")]},
          "custom_data": {"lead_event_source": "One English", "event_source": "crm"}}
    return await _post(cfg["dataset_id"], tok, [ev], cfg.get("test_code") or None)


async def stats(db: AsyncSession) -> dict:
    rows = await db.execute(select(CapiEvent.kind, CapiEvent.status, func.count()).group_by(CapiEvent.kind, CapiEvent.status))
    out: dict = {k: {"sent": 0, "pending": 0, "error": 0} for k in KINDS}
    for kind, status, n in rows:
        out.setdefault(kind, {"sent": 0, "pending": 0, "error": 0})[status] = n
    return out


async def recent(db: AsyncSession, n: int = 30) -> list[dict]:
    q = (select(CapiEvent, Lead.full_name).outerjoin(Lead, Lead.id == CapiEvent.lead_id)
         .order_by(CapiEvent.id.desc()).limit(n).execution_options(populate_existing=True))
    return [{"id": e.id, "kind": e.kind, "lead_id": e.lead_id, "lead": name, "status": e.status, "tries": e.tries,
             "error": e.error, "value": e.value, "event_time": e.event_time, "sent_at": e.sent_at}
            for e, name in await db.execute(q)]


async def retry(db: AsyncSession) -> int:
    res = await db.execute(CapiEvent.__table__.update()
                           .where(and_(CapiEvent.status == "error", CapiEvent.event_time > now() - MAX_AGE))
                           .values(status="pending", tries=0))
    return res.rowcount or 0
