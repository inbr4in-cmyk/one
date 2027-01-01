"""«Реклама»: what the Facebook / Instagram ads cost and what they brought, next to the CRM numbers (owner, 28.11.2026)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, forbidden
from app.models import AdInsight, Lead, LeadStage
from app.services import ads, meta
from app.services import crm as crm_svc
from app.services.clock import local_range, today

router = APIRouter(tags=["ads"])


def _ads(action: str):
    """«Реклама» opens with its own right (targetologist, 17.12.2026) or with finance as before."""

    async def dep(actor: Actor = require_staff()) -> Actor:
        if not (actor.can("ads", action) or actor.can("finance", "view")):
            raise forbidden()
        return actor

    return Depends(dep)

# Leads that come from the ads: the school advertises in Instagram and to WhatsApp.
AD_SOURCES = ("instagram", "whatsapp")


@router.get("/ads/report")
async def report(db: DB, actor: Actor = _ads("view"), date_from: date | None = None, date_to: date | None = None) -> dict:
    d2 = date_to or today()
    d1 = date_from or d2.replace(day=1)
    if d1 > d2:
        d1, d2 = d2, d1
    d1 = max(d1, d2 - timedelta(days=366))
    rows = list(await db.scalars(select(AdInsight).where(AdInsight.day >= d1, AdInsight.day <= d2).order_by(AdInsight.day)))

    def total(items) -> dict:
        spend = float(sum(x.spend for x in items))
        imp, clicks = sum(x.impressions for x in items), sum(x.clicks for x in items)
        return {"spend": round(spend, 2), "impressions": imp, "reach": sum(x.reach for x in items), "clicks": clicks,
                "link_clicks": sum(x.link_clicks for x in items), "results": sum(x.results for x in items),
                "ctr": round(100 * clicks / imp, 2) if imp else 0.0, "cpc": round(spend / clicks, 2) if clicks else None}

    by_day: dict = {}
    by_campaign: dict = {}
    for x in rows:
        by_day.setdefault(x.day, []).append(x)
        by_campaign.setdefault(x.campaign_id, []).append(x)
    start, end = local_range(d1, d2)
    won = select(LeadStage.id).where(LeadStage.is_won.is_(True))
    scope = [Lead.created_at >= start, Lead.created_at < end, Lead.source.in_(AD_SOURCES), Lead.archived_at.is_(None), crm_svc.not_return()]
    leads = await db.scalar(select(func.count()).select_from(Lead).where(*scope)) or 0
    paid = await db.scalar(select(func.count()).select_from(Lead).where(*scope, Lead.stage_id.in_(won))) or 0
    t = total(rows)
    return {"configured": meta.ads_ready(), "period": [d1, d2], "currency": next((x.currency for x in reversed(rows) if x.currency), ""),
            "synced_at": max((x.synced_at for x in rows), default=None), "total": t,
            "crm": {"leads": leads, "paid": paid, "cost_per_lead": round(t["spend"] / leads, 2) if leads else None,
                    "cost_per_paid": round(t["spend"] / paid, 2) if paid else None},
            "days": [{"day": d, **total(v)} for d, v in by_day.items()],
            "campaigns": sorted(({"id": k, "name": v[-1].campaign_name, **total(v)} for k, v in by_campaign.items()),
                                key=lambda r: -r["spend"])}


@router.post("/ads/sync")
async def sync_now(db: DB, actor: Actor = _ads("sync"), days: int = 30) -> dict:
    """«Обновить»: reads the statistics from Meta now (the nightly job does the same for the last week)."""
    if not meta.ads_ready():
        raise bad_request("Реклама не подключена: ключ вводится на сервере")
    try:
        out = await ads.sync(db, days=min(max(days, 1), 90))
    except RuntimeError as e:
        raise bad_request(f"Meta отказала: {e}") from None
    await write_audit(db, actor_id=actor.id, action="ads.sync", entity="ads", entity_id=0, ip=actor.ip, after=out)
    await db.commit()
    return out


# ---- «Реклама» on the dashboard (owner, 12.12.2026): one day, 7 or 30 days, against the same span before it

def _sum(items) -> dict:
    spend = float(sum(x.spend for x in items))
    res = sum(x.results for x in items)
    return {"spend": round(spend, 2), "impressions": sum(x.impressions for x in items), "clicks": sum(x.clicks for x in items),
            "results": res, "cpl": round(spend / res, 2) if res else None}


async def _crm(db, d1: date, d2: date) -> dict:
    """Ad leads (Instagram / WhatsApp) by the day things happened: came in, booked a trial, came to it, paid; and the
    money paid in these days by students who came from such a lead."""
    from app.models import LeadEvent, Payment
    from sqlalchemy import or_

    start, end = local_range(d1, d2)
    ad = [Lead.source.in_(AD_SOURCES), crm_svc.not_return()]
    leads = await db.scalar(select(func.count()).select_from(Lead).where(Lead.created_at >= start, Lead.created_at < end, *ad)) or 0
    stages = list(await db.scalars(select(LeadStage)))
    to = LeadEvent.meta["to"].as_integer()

    async def reached(cond) -> int:
        return await db.scalar(select(func.count(func.distinct(Lead.id))).join(LeadEvent, LeadEvent.lead_id == Lead.id)
                               .where(LeadEvent.at >= start, LeadEvent.at < end, cond, *ad)) or 0

    def stage(ids):
        return (LeadEvent.kind == "stage") & to.in_(ids or [-1])

    booked = await reached(stage([x.id for x in stages if x.code == "trial_booked"]))
    visited = await reached(stage([x.id for x in stages if x.code == "trial_done"]))
    paid = await reached(or_(LeadEvent.kind == "sale", stage([x.id for x in stages if x.is_won])))
    came = select(Lead.student_id).where(Lead.student_id.is_not(None), Lead.source.in_(AD_SOURCES))
    revenue = await db.scalar(select(func.coalesce(func.sum(Payment.amount - Payment.refunded), 0)).where(
        Payment.paid_at >= start, Payment.paid_at < end, Payment.student_id.in_(came))) or 0
    return {"leads": leads, "trial_booked": booked, "trial_visited": visited, "paid": paid, "revenue": float(revenue)}


@router.get("/ads/dashboard")
async def dashboard(db: DB, actor: Actor = _ads("view"), day: date | None = None, days: int = 1) -> dict:
    from app.models import AdAgeInsight
    from app.services.values import setting

    days = days if days in (1, 7, 30) else 1
    d2 = min(day or today(), today())
    d1 = d2 - timedelta(days=days - 1)
    p2 = d1 - timedelta(days=1)
    p1 = p2 - timedelta(days=days - 1)
    s1 = d2 - timedelta(days=max(days, 14) - 1)  # the little charts: at least two weeks
    rows = list(await db.scalars(select(AdInsight).where(AdInsight.day >= min(p1, s1), AdInsight.day <= d2)))
    cur = [x for x in rows if d1 <= x.day <= d2]
    prev = [x for x in rows if p1 <= x.day <= p2]
    currency = next((x.currency for x in sorted(rows, key=lambda r: r.day, reverse=True) if x.currency), "")
    from app.services import fx

    lo = min(p1, s1)
    fx_day = None
    if currency == "KZT":
        day_rate = {lo + timedelta(days=i): 1.0 for i in range((d2 - lo).days + 1)}
    else:
        if currency in ("", "USD") and meta.ads_ready():
            await fx.ensure_today(db)
        day_rate = await fx.rates(db, lo, d2) if currency in ("", "USD") else {}
        if day_rate:
            from app.models import FxRate
            fx_day = await db.scalar(select(FxRate.day).where(FxRate.code == "USD", FxRate.day <= d2).order_by(FxRate.day.desc()).limit(1))
        else:  # no bank rate known: the rate typed in by hand, if any
            manual = float(await setting(db, "ads_usd_rate") or 0)
            day_rate = {lo + timedelta(days=i): manual for i in range((d2 - lo).days + 1)} if manual > 0 else {}
    rate = day_rate.get(d2) or None
    crm_now, crm_prev = await _crm(db, d1, d2), await _crm(db, p1, p2)
    if not actor.can("finance", "view"):  # the school's money stays with finance: no revenue, no ROAS
        crm_now["revenue"] = crm_prev["revenue"] = None

    def kzt(items) -> dict:
        """spend and cost per lead in tenge, each day at that day's rate"""
        if not day_rate:
            return {"spend_kzt": None, "cpl_kzt": None}
        v = sum(float(x.spend) * day_rate.get(x.day, 0) for x in items)
        res = sum(x.results for x in items)
        return {"spend_kzt": round(v), "cpl_kzt": round(v / res) if res else None}

    def roas(t: dict, c: dict) -> float | None:
        cost = t.get("spend_kzt") or 0
        return round(c["revenue"] / cost, 2) if cost > 0 and c["revenue"] is not None else None

    t_now, t_prev = {**_sum(cur), **kzt(cur)}, {**_sum(prev), **kzt(prev)}
    series = []
    x = s1
    while x <= d2:
        items = [r for r in rows if r.day == x]
        series.append({"day": x, **_sum(items), **kzt(items)})
        x += timedelta(days=1)
    ages = {}
    for a in await db.scalars(select(AdAgeInsight).where(AdAgeInsight.day >= d1, AdAgeInsight.day <= d2)):
        g = ages.setdefault(a.age, {"age": a.age, "impressions": 0, "clicks": 0, "results": 0, "spend": 0.0})
        g["impressions"] += a.impressions
        g["clicks"] += a.clicks
        g["results"] += a.results
        g["spend"] += float(a.spend)
    imp = sum(g["impressions"] for g in ages.values())
    for g in ages.values():
        g["spend"] = round(g["spend"], 2)
        g["share"] = round(100 * g["impressions"] / imp) if imp else 0
    by_c: dict = {}
    for r in cur:
        by_c.setdefault(r.campaign_id, []).append(r)
    from app.models import AdAdInsight

    by_ad: dict = {}  # owner 14.12: each video (ad) inside its campaign
    for x in await db.scalars(select(AdAdInsight).where(AdAdInsight.day >= d1, AdAdInsight.day <= d2)):
        by_ad.setdefault(x.campaign_id, {}).setdefault(x.ad_id, []).append(x)

    def ads_of(cid: str) -> list[dict]:
        out = []
        for aid, items in by_ad.get(cid, {}).items():
            last = sorted(items, key=lambda r: r.day)[-1]
            t = _sum(items)
            out.append({"id": aid, "name": last.ad_name or aid, "adset": last.adset_name, **t, **kzt(items),
                        "ctr": round(100 * t["clicks"] / t["impressions"], 2) if t["impressions"] else None})
        return sorted(out, key=lambda r: -r["spend"])
    return {
        "configured": meta.ads_ready(), "period": [d1, d2], "prev": [p1, p2], "days": days, "currency": currency,
        "rate": rate, "rate_day": fx_day, "rate_source": "nbk" if fx_day else ("manual" if rate and currency != "KZT" else None), "synced_at": max((r.synced_at for r in rows), default=None),
        "total": {**t_now, "roas": roas(t_now, crm_now), "revenue": crm_now["revenue"]},
        "prev_total": {**t_prev, "roas": roas(t_prev, crm_prev), "revenue": crm_prev["revenue"]},
        "crm": crm_now, "crm_prev": crm_prev, "series": series,
        "by_day": [s for s in series if d1 <= s["day"] <= d2] if days > 1 else [],
        "ages": sorted(ages.values(), key=lambda g: g["age"]),
        "campaigns": sorted(({"id": k, "name": sorted(v, key=lambda r: r.day)[-1].campaign_name, **_sum(v), **kzt(v), "ads": ads_of(k)} for k, v in by_c.items()),
                            key=lambda r: -r["spend"]),
    }
