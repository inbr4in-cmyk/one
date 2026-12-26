"""«Таргет»: a person who wrote from an ad sends its ready text first (owner, 21.12.2026).

The school keeps the list of such texts (Справочники → «Откуда узнал» → «Шаблоны таргета»). A new lead from WhatsApp or
Instagram whose first message is one of them gets the target source instead of the channel.
Stored in settings["lead_target"] = {"v": {"source": code | None, "phrases": [...]}}.
"""

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, ExternalContact, ExternalMessage, Lead, LeadEvent, Setting
from app.models.crm import LeadSource
from app.services.clock import now

KEY = "lead_target"
DEFAULT_PHRASES = [
    "Здравствуйте! Хочу узнать подробнее о курсе английского",
    "Здравствуйте! Хочу записаться на бесплатный пробный урок",
]
CHANNEL_WORDS = ("ватсап", "вотсап", "whatsapp", "инста", "instagram")


def norm(text: str | None) -> str:
    """Case, emoji, punctuation and extra spaces do not matter: «Здравствуйте! 🇬🇧 Хочу…» = «здравствуйте хочу…»."""
    t = (text or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^\w]+", " ", t).split())


def matches(text: str | None, phrases: list[str]) -> bool:
    n = norm(text)
    return bool(n) and any(p and norm(p) in n for p in phrases if len(norm(p)) >= 5)


async def stored(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    v = (row.value or {}).get("v") if row else None
    if not isinstance(v, dict):
        return {"source": None, "phrases": list(DEFAULT_PHRASES)}
    return {"source": v.get("source"), "phrases": [str(x) for x in v.get("phrases") or []]}


async def config(db: AsyncSession) -> tuple[str | None, list[str]]:
    """(source code, phrases). Without a chosen source, the school's own source named «Таргет» is used."""
    from app.modules.crm.router import list_sources

    cfg = await stored(db)
    sources = await list_sources(db)
    code = cfg["source"]
    if not code or not any(s.code == code for s in sources):
        code = next((s.code for s in sources if not s.hidden and ("таргет" in s.name.lower() or "target" in s.name.lower())), None)
    return code, cfg["phrases"]


async def channel_sources(db: AsyncSession) -> set[str]:
    """Sources that only name the channel: these may be replaced by «Таргет». Others (2ГИС, рекомендация…) never."""
    from app.modules.crm.router import list_sources

    out = {LeadSource.WHATSAPP, LeadSource.INSTAGRAM}
    for s in await list_sources(db):
        if any(w in s.name.lower() for w in CHANNEL_WORDS):
            out.add(s.code)
    return out


async def source_for(db: AsyncSession, channel_source: str, text: str | None) -> str:
    code, phrases = await config(db)
    return code if code and matches(text, phrases) else channel_source


async def backfill(db: AsyncSession, commit: bool) -> dict:
    """`python -m app.jobs target-source-preview|fix`: leads from WhatsApp/Instagram whose first message is an ad
    text get the target source. Only leads whose source still names the channel; each change is in the lead history."""
    code, phrases = await config(db)
    if not code:
        print("Нет источника «Таргет»: создайте его в Справочниках")
        return {"changed": 0}
    allowed = await channel_sources(db)
    first = (select(ExternalMessage.conversation_id, func.min(ExternalMessage.at).label("at"))
             .where(ExternalMessage.direction == "in").group_by(ExternalMessage.conversation_id).subquery())
    rows = (await db.execute(
        select(Lead, ExternalMessage.text, Conversation.channel)
        .join(ExternalContact, ExternalContact.lead_id == Lead.id)
        .join(Conversation, Conversation.contact_id == ExternalContact.id)
        .join(first, first.c.conversation_id == Conversation.id)
        .join(ExternalMessage, (ExternalMessage.conversation_id == Conversation.id) & (ExternalMessage.at == first.c.at)
              & (ExternalMessage.direction == "in"))
        .order_by(Lead.id)
    )).all()
    done: set[int] = set()
    for lead, text, channel in rows:
        if lead.id in done or lead.source == code or lead.source not in allowed or not matches(text, phrases):
            continue
        done.add(lead.id)
        print(f"лид {lead.id}: {channel}, источник {lead.source} → {code}; «{(text or '')[:60]}»")
        if commit:
            db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", actor_id=None,
                             text="Источник: Таргет (первое сообщение по шаблону рекламы)",
                             meta={"source": code, "was": lead.source}))
            lead.source = code
    if commit:
        await db.commit()
    print(f"Итого: {len(done)} лидов" + ("" if commit else " (проверка, ничего не изменено)"))
    return {"changed": len(done)}
