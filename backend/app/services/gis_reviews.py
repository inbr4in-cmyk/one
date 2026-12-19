"""Reviews of the branches in 2GIS (owner, 10.12.2026): the button «Загрузить отзывы 2ГИС» reads every review of each
branch that has a 2GIS link and keeps one row per review id, so a second loading brings only the new ones.

2GIS gives reviews through its reviews API, by a key. The school's own key goes into the server settings
(OE_GIS_REVIEWS_KEY); without it nothing is asked from 2GIS. Nothing is ever changed on 2GIS's side."""
import re
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Branch, GisReview
from app.services.clock import now

HOST = "https://public-api.reviews.2gis.com/2.0/branches/{firm}/reviews"
PAGE = 50
MAX_PAGES = 60


class GisError(RuntimeError):
    pass


def firm_id(url: str | None) -> str | None:
    """https://2gis.kz/shymkent/firm/70000001098644876/tab/reviews?m=… → 70000001098644876"""
    m = re.search(r"^https://(?:[\w-]+\.)?2gis\.[a-z]{2,3}/(?:[^?#]*/)?firm/(\d{6,24})(?:[/?#]|$)", (url or "").strip())
    return m.group(1) if m else None


def ready() -> bool:
    return bool(get_settings().gis_reviews_key)


def _when(value) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.astimezone()
    except (TypeError, ValueError):
        return None


async def fetch(firm: str) -> list[dict]:
    """Every review of one card, oldest pages included. Raises GisError in plain words (never with the key)."""
    key, out = get_settings().gis_reviews_key, []
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            for page in range(MAX_PAGES):
                r = await client.get(HOST.format(firm=firm), params={
                    "limit": PAGE, "offset": page * PAGE, "sort_by": "date_created", "rated": "true", "key": key})
                if r.status_code in (401, 403):
                    raise GisError("2ГИС не принял ключ доступа к отзывам")
                if r.status_code == 404:
                    raise GisError("2ГИС не нашёл карточку по этой ссылке")
                if r.status_code != 200:
                    raise GisError(f"2ГИС ответил ошибкой {r.status_code}")
                rows = r.json().get("reviews")
                if not isinstance(rows, list):
                    raise GisError("2ГИС ответил в незнакомом виде")
                out += [x for x in rows if isinstance(x, dict)]
                if len(rows) < PAGE:
                    break
    except (httpx.HTTPError, ValueError) as e:
        raise GisError("2ГИС не отвечает, попробуйте позже") from e
    return out


def _fields(x: dict) -> dict | None:
    ext, posted = str(x.get("id") or "").strip(), _when(x.get("date_created"))
    try:
        rating = int(x.get("rating"))
    except (TypeError, ValueError):
        return None
    if not ext or len(ext) > 64 or posted is None or not 1 <= rating <= 5:
        return None
    user, answer = x.get("user") or {}, x.get("official_answer") or {}
    return {"ext_id": ext, "author": str((user.get("name") if isinstance(user, dict) else "") or "")[:255],
            "body": str(x.get("text") or "")[:20_000], "rating": rating, "posted_at": posted,
            "edited_at": _when(x.get("date_edited")),
            "reply": (str(answer.get("text") or "")[:8000] or None) if isinstance(answer, dict) else None}


async def sync(db: AsyncSession, branch_ids: set[int] | None = None) -> dict:
    """→ {"branches": [{id, name, total, added, changed, error}], "added": n}. One branch failing does not stop the other."""
    if not ready():
        raise GisError("Ключ 2ГИС для отзывов не задан на сервере")
    q = select(Branch).where(Branch.archived_at.is_(None), Branch.gis_url.is_not(None)).order_by(Branch.id)
    if branch_ids is not None:
        q = q.where(Branch.id.in_(branch_ids))
    branches = list(await db.scalars(q))
    if not branches:
        raise GisError("Укажите ссылку 2ГИС у филиала: Справочники → Кабинеты и филиалы")
    report = []
    for b in branches:
        line = {"id": b.id, "name": b.name, "total": 0, "added": 0, "changed": 0, "error": None}
        report.append(line)
        firm = firm_id(b.gis_url)
        if not firm:
            line["error"] = "Ссылка 2ГИС не похожа на карточку компании"
            continue
        try:
            rows = await fetch(firm)
        except GisError as e:
            line["error"] = str(e)
            continue
        got = {f["ext_id"]: f for f in map(_fields, rows) if f}
        line["total"] = len(got)
        have = {r.ext_id: r for r in await db.scalars(select(GisReview).where(GisReview.ext_id.in_(got)))} if got else {}
        for ext, f in got.items():
            old = have.get(ext)
            if old is None:
                db.add(GisReview(branch_id=b.id, status="new", **f))
                line["added"] += 1
            elif (old.body, old.rating, old.author, old.reply) != (f["body"], f["rating"], f["author"], f["reply"]):
                # the author edited the review (or the school answered in 2GIS): same row, no second copy
                old.body, old.rating, old.author, old.reply = f["body"], f["rating"], f["author"], f["reply"]
                old.edited_at = f["edited_at"] or now()
                line["changed"] += 1
    await db.flush()
    return {"branches": report, "added": sum(x["added"] for x in report)}
