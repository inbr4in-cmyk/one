"""«Отчёт таргетолога» in «Реклама» (owner's ТЗ, 20.12.2026). One row = day × branch × campaign, school days (UTC+5).

Meta gives the spend, impressions, clicks and conversations (ad_insights, the integration is not changed). The CRM numbers
count only «таргет» leads: created that day; on «Записан на пробный» / «Пришёл на пробный» by the day they first got
there (a lead that skipped a stage counts for both); the student's first payment of a course that day, with its sum.
"""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdDayNote, AdInsight, Branch, Lead, LeadEvent, LeadStage, NotLead, Payment, Setting, User
from app.models.identity import UserKind
from app.services import crm as crm_svc
from app.services import fx
from app.services.ad_campaigns import campaigns, idle
from app.services.clock import local, local_range
from app.services.target import config

KEY = "ad_report"
BUDGET = 300_000  # the old budget in tenge, before the director's $700 (26.12.2026)
BUDGET_USD = 700
AUDIENCES = ["Пробный урок", "Дети", "Подростки", "Взрослые вечер"]
# The creatives' settings (ТЗ 26.12.2026), the director's defaults from the targetologist's sheet
CREATIVE_DEFAULTS = {"audiences": AUDIENCES, "aud_shares": {"Пробный урок": 30, "Дети": 25, "Взрослые вечер": 25, "Подростки": 20},
                     "branch_shares": {}, "cpl_k": 1.5, "freq_max": 3.0, "per_week": 8, "few": 5, "folder": ""}
NONE = ""  # «без кампании» / «не распределено»
COUNTS = ("spend_usd", "spend", "impressions", "clicks", "results", "leads", "targeted", "booked", "visited", "paid", "revenue")


async def settings(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    v = (row.value or {}).get("v") if row else None
    v = v if isinstance(v, dict) else {}
    kinds = v.get("unqualified")
    out = {"budget": int(v.get("budget") or BUDGET),
           "budget_usd": float(v["budget_usd"]) if v.get("budget_usd") is not None else float(BUDGET_USD),
           "unqualified": [k for k in kinds if k in crm_svc.LOST_KINDS] if isinstance(kinds, list) else list(crm_svc.LOST_KINDS)}
    for k, d in CREATIVE_DEFAULTS.items():
        out[k] = v.get(k) if isinstance(v.get(k), type(d)) or (isinstance(d, float) and isinstance(v.get(k), int)) else d
    return out


async def raw(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    v = (row.value or {}).get("v") if row else None
    return dict(v) if isinstance(v, dict) else {}


def _derive(r: dict) -> dict:
    def div(a, b, k=1.0, nd=0):
        return round(k * a / b, nd) if b else None

    r["spend"] = round(r["spend"])
    r["spend_usd"] = round(r["spend_usd"], 2)
    r["ctr"] = div(r["clicks"], r["impressions"], 100, 2)
    r["cpl"] = div(r["spend"], r["leads"])
    r["cpl_target"] = div(r["spend"], r["targeted"])
    r["target_share"] = div(r["targeted"], r["leads"], 100)
    r["booked_conv"] = div(r["booked"], r["leads"], 100)
    r["cac"] = div(r["spend"], r["paid"])
    r["roas"] = div(r["revenue"], r["spend"], 1, 2)
    r["mismatch"] = r["results"] - r["leads"]
    r["mismatch_red"] = bool(r["results"] and r["leads"] < r["results"] * 0.8)
    return r


def zero() -> dict:
    return {k: 0 for k in COUNTS}


def add(into: dict, r: dict) -> None:
    for k in COUNTS:
        into[k] += r[k]


async def build(db: AsyncSession, d1: date, d2: date, branches: set[int] | None, campaign_id: str | None,
                by_creative: bool = False) -> dict:
    """Every day × branch × campaign row of d1..d2 (zeros for an empty day), for the branches given (None: all).
    by_creative (ТЗ креативов 26.12.2026): the same rows by creative instead of campaign: Meta's numbers per ad, the
    leads by their creative; the key is the creative's id as text, «noad:» for ads without a creative."""
    camps = {c["id"]: c for c in await campaigns(db)}
    ad_creative: dict[str, int] = {}
    if by_creative:
        from app.models import AdCreativeAd
        ad_creative = dict((await db.execute(select(AdCreativeAd.ad_id, AdCreativeAd.creative_id))).all())
    cfg = await settings(db)
    code, _ = await config(db)
    rows: dict[tuple, dict] = {}

    def cell(day: date, branch: int | None, cid: str | None) -> dict | None:
        if branches is not None and branch not in branches:
            return None
        if campaign_id is not None and (cid or NONE) != campaign_id:
            return None
        return rows.setdefault((day, branch or 0, cid or NONE), zero())

    usd = await fx.rates(db, d1, d2)
    if by_creative:
        from app.models import AdAdInsight
        meta_rows = await db.scalars(select(AdAdInsight).where(AdAdInsight.day >= d1, AdAdInsight.day <= d2))
    else:
        meta_rows = await db.scalars(select(AdInsight).where(AdInsight.day >= d1, AdInsight.day <= d2))
    currency = {cid: cur for cid, cur in (await db.execute(select(AdInsight.campaign_id, AdInsight.currency).distinct()))}
    for x in meta_rows:
        key = (str(ad_creative[x.ad_id]) if x.ad_id in ad_creative else "noad:") if by_creative else x.campaign_id
        c = cell(x.day, (camps.get(x.campaign_id) or {}).get("branch_id"), key)
        if c is None:
            continue
        spend = float(x.spend)
        if (getattr(x, "currency", None) or currency.get(x.campaign_id) or "").upper() == "KZT":
            c["spend"] += spend
        else:
            c["spend_usd"] += spend
            c["spend"] += spend * usd.get(x.day, 0.0)
        c["impressions"] += x.impressions
        c["clicks"] += x.clicks
        c["results"] += x.results
    if code:
        start, end = local_range(d1, d2)
        leads = {x.id: x for x in await db.scalars(select(Lead).where(Lead.source == code, Lead.archived_at.is_(None),
                                                                       crm_svc.not_return()))}

        def where(x: Lead) -> tuple[int | None, str | None]:
            return (x.branch_id or (camps.get(x.ad_campaign_id) or {}).get("branch_id"),
                    (str(x.ad_creative_id) if x.ad_creative_id else NONE) if by_creative else x.ad_campaign_id)

        lost = {s.id for s in await db.scalars(select(LeadStage).where(LeadStage.is_lost.is_(True)))}
        unq = set(cfg["unqualified"])
        staff = set(await db.scalars(select(User.phone).where(User.kind == UserKind.STAFF, User.is_active.is_(True),
                                                             User.phone.is_not(None))))
        staff |= set(await db.scalars(select(NotLead.phone).where(NotLead.phone.is_not(None))))
        for x in leads.values():
            if not (start <= x.created_at < end):
                continue
            c = cell(local(x.created_at).date(), *where(x))
            if c is None:
                continue
            c["leads"] += 1
            refused = x.stage_id in lost and (x.lost_kind or "other") in unq
            if not refused and not (x.phone and x.phone in staff):
                c["targeted"] += 1
        stages = list(await db.scalars(select(LeadStage)))
        order = {s.id: s.order for s in stages}
        main = [s for s in stages if s.code in ("trial_booked", "trial_done")]
        for key, st in (("booked", "trial_booked"), ("visited", "trial_done")):
            ref = next((s for s in main if s.code == st), None)
            if ref is None:
                continue
            ids = [s.id for s in stages if s.pipeline_id == ref.pipeline_id and not s.is_lost and not crm_svc.quiet(s)
                   and order[s.id] >= ref.order]
            to = LeadEvent.meta["to"].as_integer()
            first = (select(LeadEvent.lead_id, func.min(LeadEvent.at)).where(LeadEvent.kind == "stage", to.in_(ids),
                                                                              LeadEvent.lead_id.in_(list(leads) or [-1]))
                     .group_by(LeadEvent.lead_id))
            for lid, at in (await db.execute(first)).all():
                if start <= at < end:
                    c = cell(local(at).date(), *where(leads[lid]))
                    if c is not None:
                        c[key] += 1
        by_student = {x.student_id: x for x in leads.values() if x.student_id}
        if by_student:
            firsts = (select(Payment.student_id, func.min(Payment.paid_at)).where(
                Payment.student_id.in_(list(by_student)), Payment.category == "course", Payment.source.is_distinct_from("import"))
                .group_by(Payment.student_id))
            for sid, at in (await db.execute(firsts)).all():
                if not (start <= at < end):
                    continue
                p = await db.scalar(select(Payment).where(Payment.student_id == sid, Payment.paid_at == at, Payment.category == "course"))
                c = cell(local(at).date(), *where(by_student[sid]))
                if c is not None and p is not None:
                    c["paid"] += 1
                    c["revenue"] += int(p.amount - p.refunded)
    names = dict((await db.execute(select(Branch.id, Branch.name))).all())
    pairs = sorted({(b, cid) for _, b, cid in rows}) or [(0, NONE)]
    notes = {(n.day, n.branch_id, n.campaign_id): n.text for n in await db.scalars(
        select(AdDayNote).where(AdDayNote.day >= d1, AdDayNote.day <= d2))}
    out = []
    d = d1
    while d <= d2:
        for b, cid in pairs:
            r = rows.get((d, b, cid)) or zero()
            camp = camps.get(cid) or {}
            out.append(_derive({"day": d.isoformat(), "branch_id": b or None, "branch": names.get(b) or "Не распределено",
                                "campaign_id": cid or None, "campaign": camp.get("name") or (cid or "Без кампании"),
                                "rate": usd.get(d), "note": notes.get((d, b, cid)), **r}))
        d += timedelta(days=1)
    return {"rows": out, "campaigns": camps, "settings": cfg, "names": names}


def total(rows: list[dict], **extra) -> dict:
    t = zero()
    for r in rows:
        add(t, r)
    return _derive({**extra, **t})


def month_weeks(month: date) -> tuple[date, date]:
    """The plan of a month = its weeks whose Monday is in it (the plans section's rule): Monday..Sunday of those weeks."""
    first = month.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    mon = first + timedelta(days=(7 - first.weekday()) % 7)
    last = nxt - timedelta(days=1)
    last_mon = last - timedelta(days=last.weekday())
    return mon, last_mon + timedelta(days=6)


async def assigned(db: AsyncSession, d1: date, d2: date, branches: set[int] | None) -> dict:
    """How the «таргет» leads of the period got their campaign: by code, auto, by hand, none (with the list)."""
    code, _ = await config(db)
    out = {"code": 0, "auto": 0, "manual": 0, "none": 0, "leads": []}
    if not code:
        return out
    start, end = local_range(d1, d2)
    q = select(Lead).where(Lead.source == code, Lead.archived_at.is_(None), Lead.created_at >= start, Lead.created_at < end,
                           crm_svc.not_return())
    for x in await db.scalars(q.order_by(Lead.created_at.desc())):
        if branches is not None and x.branch_id not in branches:
            continue
        if x.ad_campaign_id:
            out[x.ad_campaign_how if x.ad_campaign_how in ("code", "auto") else "manual"] += 1
        else:
            out["none"] += 1
            if len(out["leads"]) < 200:
                out["leads"].append({"id": x.id, "name": x.full_name, "created_at": x.created_at, "branch_id": x.branch_id})
    return out


def campaign_rows(data: dict, on: date) -> list[dict]:
    by: dict[str, list[dict]] = {}
    for r in data["rows"]:
        by.setdefault(r["campaign_id"] or NONE, []).append(r)
    out = []
    for cid, rs in by.items():
        c = data["campaigns"].get(cid) or {}
        t = total(rs)
        out.append({**t, "campaign_id": cid or None, "campaign": rs[0]["campaign"], "branch_id": c.get("branch_id"),
                    "branch": data["names"].get(c.get("branch_id")) or "Не распределено", "code": c.get("code"),
                    "first_day": c.get("first_day"), "last_spend": c.get("last_spend"),
                    "status": None if not cid else "idle" if idle(c, on) else "active",
                    "goal": c.get("goal"), "creative": c.get("creative"), "budget": c.get("budget"), "decision": c.get("decision")})
    return sorted(out, key=lambda r: -r["spend"])
