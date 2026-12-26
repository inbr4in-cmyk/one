"""Owner, 17.12.2026: the content plan marks itself «Вышло» from Instagram.

Every hour the platform reads the posts, Reels and live stories of the school's accounts and matches them with plan
lines by account, day (school time) and kind (stories / Reels / post). A line marked by a person is never touched;
a line marked by the platform only grows (a story that expired after 24 hours still counts).
"""
import re
from datetime import date, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plan import ContentPlanItem
from app.services import meta
from app.services.clock import local, local_day_start, now, today

AUTO = "Instagram (авто)"


def kind_of_format(fmt: str | None) -> str | None:
    f = (fmt or "").lower()
    if re.search(r"stor|сторис|сториз|истори", f):
        return "STORY"
    if re.search(r"reel|рилс|риелс|рилз", f):
        return "REELS"
    if re.search(r"пост|post|карусел|carousel|фото|photo|feed|лент", f):
        return "FEED"
    return None


def kind_of_media(m: dict) -> str:
    t = (m.get("media_product_type") or "").upper()
    if t in ("STORY", "REELS"):
        return t
    return "FEED"


def _account_of(item_account: str | None, usernames: list[str]) -> str | None:
    a = (item_account or "").lower()
    for u in sorted(usernames, key=len, reverse=True):
        if u and u in a:
            return u
    bare = a.strip().lstrip("@").strip()  # «@1eng» or «1eng kz» written in the plan
    for u in usernames:
        if bare and (u.startswith(bare) and (len(bare) == len(u) or u[len(bare)] == ".") or bare.replace(" ", ".") == u):
            return u
    return None  # a line without an account (shooting, videographer's work) is never matched


def plain(link: str | None) -> str:
    """https://www.instagram.com/reel/X/?igsh=… and …/reel/X are the same post."""
    return (link or "").split("?")[0].rstrip("/").lower().replace("://instagram.com", "://www.instagram.com")


def match(items: list[ContentPlanItem], media: dict[str, list[dict]]) -> int:
    """media: username → list of media. Returns the number of lines changed."""
    usernames = [u for u in media if u]
    buckets: dict[tuple[str, date, str], list[dict]] = {}
    for u, rows in media.items():
        for m in rows:
            ts = meta._ts(m.get("timestamp"))
            if ts.year < 2000:
                continue
            buckets.setdefault((u, local(ts).date(), kind_of_media(m)), []).append(m)
    for v in buckets.values():
        v.sort(key=lambda m: str(m.get("timestamp")))
    lines: dict[tuple[str, date, str], list[ContentPlanItem]] = {}
    for it in items:
        k, u = kind_of_format(it.format), _account_of(it.account, usernames)
        if k and u:
            lines.setdefault((u, it.day, k), []).append(it)
    changed = 0
    t = now()
    for key, its in lines.items():
        got = buckets.get(key) or []
        # lines a person marked take their share first, the rest goes to automatic ones in the plan's order
        left = len(got) - sum((i.done_qty if i.done_qty is not None else i.qty) for i in its
                              if i.status == "published" and i.note != AUTO)
        used = 0
        for it in sorted(its, key=lambda i: (i.position, i.id or 0)):
            if it.marked_by is not None or (it.status not in ("planned", "ready", "missed") and it.note != AUTO):
                continue
            n = max(0, min(it.qty, left))
            left -= n
            prev = it.done_qty if (it.status == "published" and it.note == AUTO) else 0
            n = max(n, prev or 0)
            if n <= 0:
                continue
            link = (got[min(used, len(got) - 1)].get("permalink") or "")[:500] or it.link if got else it.link
            used += n
            if it.status != "published" or it.done_qty != n or it.note != AUTO:
                it.status, it.done_qty, it.note, it.marked_at = "published", n, AUTO, t
                it.link = link
                changed += 1
    return changed


async def sync(db: AsyncSession, days: int | None = 3, commit: bool = True) -> dict:
    """days=None: every plan day up to today (owner 17.12.2026: «до сегодняшнего»). Stories older than 24 hours are
    not given by Instagram, so past stories lines are left as they are."""
    q = select(ContentPlanItem).where(ContentPlanItem.day <= today())
    if days is not None:
        q = q.where(ContentPlanItem.day >= today() - timedelta(days=days - 1))
    items = list(await db.scalars(q))
    if not items:
        return {"items": 0}
    first = min(i.day for i in items)
    media: dict[str, list[dict]] = {}
    async with httpx.AsyncClient(timeout=20) as client:
        accs, problems = await meta.ig_accounts(client)
        for acc in accs:
            rows, p = await meta.ig_recent(client, acc, local_day_start(first), pages=40)
            problems += p
            media[str(acc.get("username") or "").lower()] = rows
    before = {i.id: (i.status, i.done_qty) for i in items}
    changed = match(items, media)
    report = []
    for i in sorted(items, key=lambda x: (x.day, x.position)):
        if before[i.id] != (i.status, i.done_qty):
            report.append(f"{i.day} {i.account or ''} {i.format} {i.code}: {before[i.id][0]} -> {i.status} {i.done_qty}/{i.qty} {i.link or ''}")
    if days is None:  # the one-off check from the command line prints what it does
        for line in report:
            print(line)
        links = {plain(i.link) for i in items if i.link}
        for u, rows in media.items():
            for m in rows:
                if plain(m.get("permalink")) not in links and meta._ts(m.get("timestamp")) >= local_day_start(first):
                    print(f"not in the plan: @{u} {local(meta._ts(m.get('timestamp'))):%Y-%m-%d %H:%M} {kind_of_media(m)} {m.get('permalink')}")
    if commit:
        await db.commit()
    else:
        await db.rollback()
    return {"items": len(items), "from": first.isoformat(), "accounts": sorted(media),
            "media": sum(len(v) for v in media.values()), "changed": changed, "saved": commit, "problems": problems}
