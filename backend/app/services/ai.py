"""The school's Claude API key and what it costs (owner, 23.12.2026).

The owner pastes the key into Настройки himself: it is stored encrypted, never shown again, never logged. The night bot
and the «ИИ-помощник» page share it. The env OE_ANTHROPIC_API_KEY stays as a fallback. Each answer's tokens are priced
and summed per month; above the owner's monthly cap the AI stops (the bot falls back to its free answers)."""
import base64
import hashlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Setting
from app.services.clock import local, now

KEY_ROW = "ai_key"
CFG_ROW = "ai"
USAGE_ROW = "ai_usage"
MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}
# $ per million tokens: input, output (cache reads ≈ 5% of input, cache writes 125%)
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}
DEFAULT = {"assistant_model": "sonnet", "month_cap_usd": 30, "assistant_daily": 40}


def _fernet():
    from cryptography.fernet import Fernet

    s = get_settings()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"ai-key:{s.jwt_secret}".encode()).digest()))


async def _row(db: AsyncSession, key: str) -> Setting | None:
    return await db.scalar(select(Setting).where(Setting.key == key))


async def api_key(db: AsyncSession) -> str:
    row = await _row(db, KEY_ROW)
    sealed = (row.value or {}).get("v") if row else None
    if isinstance(sealed, str) and sealed:
        try:
            return _fernet().decrypt(sealed.encode()).decode()
        except Exception:
            return ""
    return get_settings().anthropic_api_key or ""


async def set_key(db: AsyncSession, key: str | None, actor_id: int) -> None:
    row = await _row(db, KEY_ROW)
    value = {"v": _fernet().encrypt(key.encode()).decode() if key else "", "tail": key[-4:] if key else ""}
    if row is None:
        db.add(Setting(key=KEY_ROW, value=value, updated_by=actor_id))
    else:
        row.value, row.updated_by = value, actor_id


async def key_info(db: AsyncSession) -> dict:
    row = await _row(db, KEY_ROW)
    v = row.value if row else {}
    if v and v.get("v"):
        return {"set": True, "where": "settings", "tail": v.get("tail") or ""}
    return {"set": bool(get_settings().anthropic_api_key), "where": "server" if get_settings().anthropic_api_key else None, "tail": ""}


async def config(db: AsyncSession) -> dict:
    row = await _row(db, CFG_ROW)
    v = (row.value or {}).get("v") if row else None
    return {**DEFAULT, **(v if isinstance(v, dict) else {})}


def month() -> str:
    return f"{local(now()):%Y-%m}"


def cost(model: str, usage) -> float:
    pin, pout = PRICES.get(model, PRICES["claude-opus-5-5"])
    get = (lambda k: getattr(usage, k, 0) or 0) if not isinstance(usage, dict) else (lambda k: usage.get(k) or 0)
    return (get("input_tokens") * pin + get("cache_read_input_tokens") * pin * 0.05
            + get("cache_creation_input_tokens") * pin * 1.25 + get("output_tokens") * pout) / 1_000_000


async def usage(db: AsyncSession) -> dict:
    row = await _row(db, USAGE_ROW)
    v = (row.value or {}).get("v") if row else None
    return v if isinstance(v, dict) else {}


async def record(db: AsyncSession, model: str, u, who: str) -> float:
    """Add one call's price to this month's sums ({month: {bot, assistant, calls}})."""
    c = cost(model, u)
    row = await _row(db, USAGE_ROW)
    data = dict((row.value or {}).get("v") or {}) if row else {}
    m = dict(data.get(month()) or {})
    m[who] = round(float(m.get(who) or 0) + c, 6)
    m["calls"] = int(m.get("calls") or 0) + 1
    data[month()] = m
    if row is None:
        db.add(Setting(key=USAGE_ROW, value={"v": data}))
    else:
        row.value = {"v": data}
    return c


async def spent(db: AsyncSession) -> float:
    m = (await usage(db)).get(month()) or {}
    return round(float(m.get("bot") or 0) + float(m.get("assistant") or 0), 4)


async def over_cap(db: AsyncSession) -> bool:
    cap = float((await config(db)).get("month_cap_usd") or 0)
    return cap > 0 and await spent(db) >= cap


async def client(db: AsyncSession):
    import anthropic

    return anthropic.AsyncAnthropic(api_key=await api_key(db), timeout=90.0, max_retries=2)
