"""SMM «Статистика» and «Конкуренты» (ТЗ SMM v5 п. 6.3, 15; owner 19.12.2026). Data from 07.12.2026 only."""
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, not_found
from app.core.schemas import In
from app.models import ContentPlanItem, Lead, LeadEvent, LeadStage, User
from app.models.plan import SmmCompetitor, SmmMedia, SmmStat
from app.services import smm
from app.services.clock import local, local_day_start, now, today

router = APIRouter(tags=["smm"])
FIRST = date(2026, 12, 7)  # ТЗ: the section keeps data from the week of 07.12.2026


def _row(r: SmmStat | None, platform: str) -> dict:
    return {"platform": platform, **{k: getattr(r, k) if r else None for k in smm.FIELDS},
            "auto": list(r.auto or []) if r else [], "check": r.check if r else None}


async def _crm(db, d1: date, d2: date) -> list[dict]:
    """Leads of the week by source: how many came, reached a trial, paid (like /crm/analytics)."""
    from app.modules.crm.router import list_sources

    start, end = local_day_start(d1), local_day_start(d2 + timedelta(days=1))
    leads = list(await db.scalars(select(Lead).where(Lead.created_at >= start, Lead.created_at < end, Lead.source != "return")))
    if not leads:
        return []
    stages = {s.id: s for s in await db.scalars(select(LeadStage))}
    reached: dict[int, set[str]] = {x.id: {stages[x.stage_id].code} if x.stage_id in stages else set() for x in leads}
    for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id.in_([x.id for x in leads]), LeadEvent.kind == "stage")):
        st = stages.get((e.meta or {}).get("to"))
        if st:
            reached[e.lead_id].add(st.code)
    names = {s.code: s.name for s in await list_sources(db)}
    by: dict[str, dict] = {}
    for x in leads:
        r = by.setdefault(x.source, {"source": x.source, "name": names.get(x.source, x.source), "leads": 0, "trials": 0, "paid": 0})
        r["leads"] += 1
        got = reached[x.id]
        if got & {"trial_booked", "trial_done", "paid"}:
            r["trials"] += 1
        if "paid" in got or (x.stage_id in stages and stages[x.stage_id].is_won):
            r["paid"] += 1
    return sorted(by.values(), key=lambda r: -r["leads"])


@router.get("/smm/stats")
async def stats(db: DB, week: date | None = None, actor: Actor = require("content", "view")) -> dict:
    w = max(smm.monday(week or today()), FIRST)
    rows = {(r.platform): r for r in await db.scalars(select(SmmStat).where(SmmStat.week_start == w))}
    first = max(FIRST, w - timedelta(weeks=11))
    hist = list(await db.scalars(select(SmmStat).where(SmmStat.week_start >= first, SmmStat.week_start <= w).order_by(SmmStat.week_start)))
    history = [{"week": h.week_start, "platform": h.platform, **{k: getattr(h, k) for k in smm.FIELDS}} for h in hist]
    media = list(await db.scalars(select(SmmMedia).where(SmmMedia.posted_at >= local_day_start(w),
                                                         SmmMedia.posted_at < local_day_start(w + timedelta(days=7)))))
    top = sorted(media, key=lambda m: (-(m.likes or 0), -(m.comments or 0)))[:5]
    # average likes by rubric and language: plan lines whose link is the post
    from app.services.content_ig import plain

    items = list(await db.scalars(select(ContentPlanItem).where(ContentPlanItem.week_start == w, ContentPlanItem.link.is_not(None))))
    by_link = {plain(i.link): i for i in items}
    groups: dict[tuple[str, str], list[int]] = {}
    for m in media:
        it = by_link.get(plain(m.permalink))
        if not it or m.likes is None:
            continue
        for kind, val in (("rubric", it.rubric), ("lang", it.lang)):
            if val:
                groups.setdefault((kind, val.strip()), []).append(m.likes)
    avg = [{"kind": k, "name": n, "posts": len(v), "likes": round(sum(v) / len(v))} for (k, n), v in groups.items()]
    return {"week_start": w, "week_end": w + timedelta(days=6), "first": FIRST,
            "rows": [_row(rows.get(p), p) for p in smm.PLATFORMS] + [_row(r, p) for p, r in rows.items() if p not in smm.PLATFORMS],
            "history": history,
            "top": [{"permalink": m.permalink, "kind": m.kind, "caption": m.caption, "likes": m.likes, "comments": m.comments,
                     "posted_at": local(m.posted_at)} for m in top],
            "avg": sorted(avg, key=lambda r: (r["kind"], -r["likes"])),
            "crm": await _crm(db, w, w + timedelta(days=6)),
            "can_edit": actor.can("content", "edit")}


class StatIn(In):
    week_start: date
    platform: str = Field(min_length=2, max_length=32)
    followers: int | None = Field(default=None, ge=0, le=10**9)
    posts: int | None = Field(default=None, ge=0, le=10**6)
    reach: int | None = Field(default=None, ge=0, le=10**10)
    views: int | None = Field(default=None, ge=0, le=10**10)
    likes: int | None = Field(default=None, ge=0, le=10**9)
    comments: int | None = Field(default=None, ge=0, le=10**9)
    saves: int | None = Field(default=None, ge=0, le=10**9)
    shares: int | None = Field(default=None, ge=0, le=10**9)
    check: str | None = Field(default=None, max_length=255)


@router.put("/smm/stats")
async def save_stat(body: StatIn, db: DB, actor: Actor = require("content", "edit")) -> dict:
    w = smm.monday(body.week_start)
    if w < FIRST or w > smm.monday(today()):
        raise bad_request("Неделя: с 07.12.2026 по текущую")
    plat = smm.platform_name(body.platform)
    row = await smm._stat(db, w, plat)
    before = _row(row, plat) if row.id else None
    auto = set(row.auto or [])
    for k in smm.FIELDS:
        v = getattr(body, k)
        if v != getattr(row, k):
            setattr(row, k, v)
            auto.discard(k)  # typed by a person: the platform no longer changes it
    row.auto, row.check, row.updated_by = sorted(auto), (body.check or "").strip() or None, actor.id
    await write_audit(db, actor_id=actor.id, action="smm.stats", entity="smm_stat", entity_id=row.id, ip=actor.ip,
                      before=before, after=_row(row, plat))
    await db.commit()
    return _row(row, plat)


# ---------- «Конкуренты» ----------

def _comp(c: SmmCompetitor, names: dict[int, str]) -> dict:
    return {"id": c.id, "report_date": c.report_date, "competitor": c.competitor, "news": c.news, "takeaway": c.takeaway,
            "source": c.source, "trend": c.trend, "unconfirmed": c.unconfirmed, "created_by": names.get(c.created_by or 0)}


@router.get("/smm/competitors")
async def competitors(db: DB, competitor: str | None = None, date_from: date | None = None, date_to: date | None = None,
                      actor: Actor = require("content", "view")) -> dict:
    base = select(SmmCompetitor).where(SmmCompetitor.archived_at.is_(None), SmmCompetitor.report_date >= FIRST)
    every = list(await db.scalars(base))
    q = base
    if competitor:
        q = q.where(SmmCompetitor.competitor == competitor)
    if date_from:
        q = q.where(SmmCompetitor.report_date >= date_from)
    if date_to:
        q = q.where(SmmCompetitor.report_date <= date_to)
    rows = list(await db.scalars(q.order_by(SmmCompetitor.report_date.desc(), SmmCompetitor.id)))
    ids = {c.created_by for c in rows if c.created_by}
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}
    return {"rows": [_comp(c, names) for c in rows], "names": sorted({c.competitor for c in every}),
            "dates": sorted({c.report_date for c in every}, reverse=True), "can_edit": actor.can("content", "edit")}


class CompIn(In):
    report_date: date
    competitor: str = Field(min_length=2, max_length=255)
    news: str = Field(min_length=2, max_length=5000)
    takeaway: str | None = Field(default=None, max_length=3000)
    source: str | None = Field(default=None, max_length=1000)
    trend: str | None = Field(default=None, max_length=255)
    unconfirmed: bool = False


def _fill(c: SmmCompetitor, b: CompIn) -> None:
    if b.report_date < FIRST or b.report_date > today() + timedelta(days=1):
        raise bad_request("Дата отчёта: с 07.12.2026 по сегодня")
    c.report_date, c.competitor, c.news = b.report_date, b.competitor.strip(), b.news.strip()
    c.takeaway, c.source = (b.takeaway or "").strip() or None, (b.source or "").strip() or None
    c.trend, c.unconfirmed = (b.trend or "").strip() or None, b.unconfirmed


@router.post("/smm/competitors", status_code=201)
async def add_competitor(body: CompIn, db: DB, actor: Actor = require("content", "edit")) -> dict:
    c = SmmCompetitor(created_by=actor.id)
    _fill(c, body)
    db.add(c)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="smm.competitor", entity="smm_competitor", entity_id=c.id, ip=actor.ip,
                      after={"date": str(c.report_date), "competitor": c.competitor})
    await db.commit()
    return _comp(c, {})


@router.put("/smm/competitors/{cid}")
async def edit_competitor(cid: int, body: CompIn, db: DB, actor: Actor = require("content", "edit")) -> dict:
    c = await db.get(SmmCompetitor, cid)
    if c is None or c.archived_at:
        raise not_found("Запись")
    before = {"date": str(c.report_date), "competitor": c.competitor, "news": c.news[:200]}
    _fill(c, body)
    await write_audit(db, actor_id=actor.id, action="smm.competitor", entity="smm_competitor", entity_id=c.id, ip=actor.ip,
                      before=before, after={"date": str(c.report_date), "competitor": c.competitor, "news": c.news[:200]})
    await db.commit()
    return _comp(c, {})


@router.delete("/smm/competitors/{cid}", status_code=204)
async def remove_competitor(cid: int, db: DB, actor: Actor = require("content", "edit")) -> None:
    c = await db.get(SmmCompetitor, cid)
    if c is None or c.archived_at:
        raise not_found("Запись")
    c.archived_at = now()  # kept in the database, hidden from the list
    await write_audit(db, actor_id=actor.id, action="smm.competitor.delete", entity="smm_competitor", entity_id=c.id, ip=actor.ip,
                      before={"date": str(c.report_date), "competitor": c.competitor})
    await db.commit()
