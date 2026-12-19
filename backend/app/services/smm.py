"""SMM statistics and live streams (ТЗ SMM v5 п. 6.3, 9, 15; owner 19.12.2026).

Instagram gives the platform the school's subscribers and, for every post and Reels, likes and comments; reach,
views, saves and shares need a Meta permission the owner did not want (17.12.2026), so those are typed by hand.
A number typed by a person is never overwritten by the platform.
"""
import re
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plan import ContentPlanItem, SmmMedia, SmmStat
from app.services import meta
from app.services.clock import local, local_day_start, now, today

FIELDS = ("followers", "posts", "reach", "views", "likes", "comments", "saves", "shares")
AUTO_FIELDS = ("followers", "posts", "likes", "comments")
PLATFORMS = ("Instagram", "TikTok")
LIVE = "Эфир (авто)"
MEDIA_FIELDS = meta.MEDIA_FIELDS + ",like_count,comments_count,caption"


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def is_live(fmt: str | None) -> bool:
    return bool(re.search(r"эфир|live|прям", (fmt or "").lower()))


async def _stat(db: AsyncSession, week: date, platform: str) -> SmmStat:
    row = await db.scalar(select(SmmStat).where(SmmStat.week_start == week, SmmStat.platform == platform))
    if row is None:
        row = SmmStat(week_start=week, platform=platform, auto=[])
        db.add(row)
    return row


def put_auto(row: SmmStat, values: dict) -> None:
    """Fill what the platform counted, but only fields nobody typed by hand."""
    auto = set(row.auto or [])
    for k, v in values.items():
        if v is None:
            continue
        if getattr(row, k) is None or k in auto:
            setattr(row, k, int(v))
            auto.add(k)
    row.auto = sorted(auto)


async def refresh(db: AsyncSession) -> dict:
    """Every hour: posts and Reels of this and last week with likes and comments, subscribers now."""
    since = local_day_start(monday(today()) - timedelta(days=7))
    out: dict = {"media": 0}
    async with httpx.AsyncClient(timeout=20) as client:
        accs, problems = await meta.ig_accounts(client)
        followers = None
        for acc in accs:
            rows, p = await meta.ig_recent(client, acc, since, pages=6, fields=MEDIA_FIELDS, stories=False)
            problems += p
            f = await meta.ig_followers(client, acc)
            followers = (followers or 0) + f if f is not None else followers
            ids = [str(m.get("id")) for m in rows if m.get("id")]
            have = {m.media_id: m for m in await db.scalars(select(SmmMedia).where(SmmMedia.media_id.in_(ids)))} if ids else {}
            for m in rows:
                ts = meta._ts(m.get("timestamp"))
                if not m.get("id") or ts.year < 2000:
                    continue
                row = have.get(str(m["id"])) or SmmMedia(media_id=str(m["id"]))
                if row.id is None:
                    db.add(row)
                row.username = str(acc.get("username") or "")[:120]
                row.kind = "REELS" if (m.get("media_product_type") or "").upper() == "REELS" else "FEED"
                row.posted_at, row.permalink = ts, (m.get("permalink") or "")[:500] or None
                row.caption = (m.get("caption") or "")[:300] or None
                row.likes, row.comments = m.get("like_count"), m.get("comments_count")
                out["media"] += 1
    await db.flush()
    for week in (monday(today()) - timedelta(days=7), monday(today())):
        media = list(await db.scalars(select(SmmMedia).where(SmmMedia.posted_at >= local_day_start(week),
                                                             SmmMedia.posted_at < local_day_start(week + timedelta(days=7)))))
        vals = {"posts": len(media), "likes": sum(m.likes or 0 for m in media), "comments": sum(m.comments or 0 for m in media)}
        if week == monday(today()):
            vals["followers"] = followers
        if accs:
            put_auto(await _stat(db, week, "Instagram"), vals)
    await db.commit()
    out["problems"] = problems
    return out


async def _people(db: AsyncSession) -> list[int]:
    from app.models.identity import Role, UserRole
    from app.modules.content_plan import _people as people

    owners = list(await db.scalars(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "owner")))
    return sorted(set(owners) | set(await people(db, ("smm", "смм"))))


async def live_check(db: AsyncSession, kv=None) -> dict:
    """Every 5 minutes on a day with a stream in the plan: from an hour before its time to three hours after,
    a live broadcast of the school's account marks the line «Вышло»; 30 minutes after the time with no broadcast
    the director and the SMM get a notice (ТЗ п. 9)."""
    from app.modules.content_plan import planned_at
    from app.services.messaging import notify_user

    t = now()
    items = [i for i in await db.scalars(select(ContentPlanItem).where(ContentPlanItem.day == today(),
                                                                       ContentPlanItem.status.in_(("planned", "ready"))))
             if is_live(i.format) and i.marked_by is None]
    out = {"lines": len(items), "found": 0, "alerts": 0}
    window = [i for i in items if planned_at(i) - timedelta(hours=1) <= t <= planned_at(i) + timedelta(hours=3)]
    if window and meta.ig_token():
        async with httpx.AsyncClient(timeout=20) as client:
            accs, _ = await meta.ig_accounts(client)
            for acc in accs:
                live, err = await meta.ig_live(client, acc)
                if err:
                    out["problem"] = err
                if live:
                    it = window[0]
                    it.status, it.done_qty, it.marked_at = "published", 1, t
                    it.note = f"{LIVE}: @{acc.get('username')} в эфире с {local(t):%H:%M}"
                    out["found"] += 1
                    items.remove(it)
    for it in items:
        if t >= planned_at(it) + timedelta(minutes=30) and (kv is None or not await kv.get(f"once:live-alert:{it.id}")):
            if kv is not None:
                await kv.set(f"once:live-alert:{it.id}", "1", 2 * 86400)
            for uid in await _people(db):
                await notify_user(db, uid, "task", f"Эфир {it.code} не найден",
                                  f"По плану {it.time_text or ''}: {it.topic[:120]}. Прошло 30 минут, эфира в Instagram нет.",
                                  link="/content-plan")
            out["alerts"] += 1
    await db.commit()
    return out


def has_live_today(items: list[ContentPlanItem]) -> bool:
    return any(is_live(i.format) for i in items)


def parse_int(v) -> int | None:
    """«15.400», «15 400», «15,400» → 15400."""
    if v is None or v == "":
        return None
    if isinstance(v, int):
        return v
    d = re.sub(r"[\s.,\u00a0]", "", str(v))
    return int(d) if d.isdigit() else None


def platform_name(v: str) -> str:
    x = (v or "").strip().lower().replace(" ", "")
    return "TikTok" if "tik" in x else "Instagram" if "insta" in x else (v or "").strip()[:32]


async def import_file(db: AsyncSession, path: str, commit: bool) -> dict:
    """`python -m app.jobs smm-import-preview|fix <file.json>`: the old «SMM-отчётность» data from 07.12.2026
    (ТЗ п. 10, 15). {"stats": [{week_start, platform, followers…, check}], "competitors": [{report_date, competitor,
    news, takeaway, source, trend, unconfirmed}]}. Existing weeks and the same competitor notes are skipped."""
    import json

    from app.models.plan import SmmCompetitor

    data = json.load(open(path, encoding="utf-8"))
    out = {"stats_added": 0, "stats_skipped": 0, "competitors_added": 0, "competitors_skipped": 0}
    for r in data.get("stats") or []:
        week, plat = date.fromisoformat(r["week_start"]), platform_name(r["platform"])
        if week < date(2026, 12, 7):
            continue  # ТЗ: nothing before 07.12.2026
        if await db.scalar(select(SmmStat.id).where(SmmStat.week_start == week, SmmStat.platform == plat)):
            out["stats_skipped"] += 1
            continue
        db.add(SmmStat(week_start=week, platform=plat, auto=[], check=(r.get("check") or None),
                       **{k: parse_int(r.get(k)) for k in FIELDS}))
        out["stats_added"] += 1
        print(f"stat {week} {plat}: " + ", ".join(f"{k}={parse_int(r.get(k))}" for k in FIELDS) + (f" ({r['check']})" if r.get("check") else ""))
    for r in data.get("competitors") or []:
        d = date.fromisoformat(r["report_date"])
        if d < date(2026, 12, 7):
            continue
        news = str(r["news"]).strip()
        dup = await db.scalar(select(SmmCompetitor.id).where(SmmCompetitor.report_date == d, SmmCompetitor.competitor == str(r["competitor"])[:255],
                                                             SmmCompetitor.news == news))
        if dup:
            out["competitors_skipped"] += 1
            continue
        db.add(SmmCompetitor(report_date=d, competitor=str(r["competitor"]).strip()[:255], news=news,
                             takeaway=(r.get("takeaway") or "").strip() or None, source=(r.get("source") or "").strip() or None,
                             trend=(r.get("trend") or "").strip()[:255] or None, unconfirmed=bool(r.get("unconfirmed"))))
        out["competitors_added"] += 1
        print(f"competitor {d} {r['competitor']}")
    if commit:
        await db.commit()
    else:
        await db.rollback()
    out["saved"] = commit
    return out


def week_of(dt: datetime) -> date:
    return monday(local(dt).date())
