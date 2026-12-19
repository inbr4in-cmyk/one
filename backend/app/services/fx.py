"""Official tenge rates of the National Bank of Kazakhstan (owner, 12.12.2026: «доллар курс делай онлайн»).

The bank publishes the rates of a day as a small public XML file, no key:
https://nationalbank.kz/rss/get_rates.cfm?fdate=DD.MM.YYYY → <item><title>USD</title><description>520.13</description><quant>1</quant></item>
The file is read with plain text matching (no XML parser, so no entity tricks), each day is kept in fx_rates,
and a day without its own rate (a failed request) uses the last known one before it.
"""
import logging
import re
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FxRate
from app.services.clock import now, today

log = logging.getLogger(__name__)
URL = "https://nationalbank.kz/rss/get_rates.cfm"
_ITEM = re.compile(r"<item>(.*?)</item>", re.S | re.I)
_last_try: dict[str, float] = {}


def _tag(block: str, name: str) -> str | None:
    m = re.search(rf"<{name}>\s*([^<]*?)\s*</{name}>", block, re.I)
    return m.group(1) if m else None


def parse(xml: str, code: str = "USD") -> Decimal | None:
    """The tenge price of ONE unit of `code` from the bank's file, or None."""
    for block in _ITEM.findall(xml or ""):
        if (_tag(block, "title") or "").upper() != code:
            continue
        try:
            value = Decimal((_tag(block, "description") or "").replace(",", "."))
            quant = Decimal((_tag(block, "quant") or "1").replace(",", ".")) or Decimal(1)
        except InvalidOperation:
            return None
        rate = value / quant
        return rate if Decimal("1") < rate < Decimal("100000") else None
    return None


async def fetch(day: date, code: str = "USD") -> Decimal | None:
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.get(URL, params={"fdate": day.strftime("%d.%m.%Y")})
            r.raise_for_status()
            return parse(r.text, code)
    except httpx.HTTPError as e:
        log.warning("fx rate %s %s not read: %s", code, day, e)
        return None


async def sync(db: AsyncSession, days: int = 1, code: str = "USD") -> dict:
    """Read the days of the last `days` that have no rate yet (today is read again: the bank may publish it later)."""
    d2 = today()
    have = set(await db.scalars(select(FxRate.day).where(FxRate.code == code, FxRate.day > d2 - timedelta(days=days), FxRate.day < d2)))
    got, failed = 0, 0
    for i in range(min(max(days, 1), 120)):
        d = d2 - timedelta(days=i)
        if d in have:
            continue
        rate = await fetch(d, code)
        if rate is None:
            failed += 1
            continue
        row = await db.scalar(select(FxRate).where(FxRate.day == d, FxRate.code == code))
        if row is None:
            db.add(FxRate(day=d, code=code, kzt=rate, synced_at=now()))
        else:
            row.kzt, row.synced_at = rate, now()
        got += 1
    await db.flush()
    return {"read": got, "failed": failed}


async def ensure_today(db: AsyncSession, code: str = "USD") -> None:
    """Called when the dashboard opens: read today's rate if it is not there yet, at most once in 30 minutes."""
    if await db.scalar(select(FxRate.id).where(FxRate.code == code, FxRate.day == today())):
        return
    if time.monotonic() - _last_try.get(code, -1e9) < 1800:
        return
    _last_try[code] = time.monotonic()
    await sync(db, 1, code)
    await db.commit()


async def rates(db: AsyncSession, d1: date, d2: date, code: str = "USD") -> dict[date, float]:
    """The rate of every day d1..d2: its own, else the last known before it (empty if none is known at all)."""
    rows = list(await db.scalars(select(FxRate).where(FxRate.code == code, FxRate.day <= d2).order_by(FxRate.day)))
    if not rows:
        return {}
    out, i, last = {}, 0, None
    d = d1
    while d <= d2:
        while i < len(rows) and rows[i].day <= d:
            last = float(rows[i].kzt)
            i += 1
        if last is None:
            last = float(rows[0].kzt)  # the days before the first known rate use the earliest one
        out[d] = last
        d += timedelta(days=1)
    return out
