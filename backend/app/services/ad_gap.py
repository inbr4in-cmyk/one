"""`python -m app.jobs target-gap 2026-12-05 2026-12-18`: why Meta counts more conversations than the CRM has «таргет»
leads (ТЗ таргетолога, 20.12.2026). Read only; prints numbers, never names or phones."""
from collections import Counter
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdInsight, Conversation, ExternalContact, ExternalMessage, Lead
from app.services.ad_campaigns import by_code
from app.services.clock import local, local_range
from app.services.target import config, matches


async def run(db: AsyncSession, d1: date, d2: date) -> dict:
    start, end = local_range(d1, d2)
    code, phrases = await config(db)
    meta = await db.scalar(select(func.coalesce(func.sum(AdInsight.results), 0)).where(AdInsight.day >= d1, AdInsight.day <= d2)) or 0
    leads = await db.scalar(select(func.count()).select_from(Lead).where(Lead.source == code, Lead.created_at >= start,
                                                                         Lead.created_at < end)) if code else 0
    firsts = (select(ExternalMessage.conversation_id, func.min(ExternalMessage.at).label("at"))
              .where(ExternalMessage.direction == "in").group_by(ExternalMessage.conversation_id).subquery())
    rows = (await db.execute(select(Conversation, ExternalContact, firsts.c.at).join(firsts, firsts.c.conversation_id == Conversation.id)
                             .join(ExternalContact, ExternalContact.id == Conversation.contact_id)
                             .where(firsts.c.at >= start, firsts.c.at < end))).all()
    out: Counter = Counter()
    days: Counter = Counter()
    for conv, contact, at in rows:
        first = await db.scalar(select(ExternalMessage.text).where(ExternalMessage.conversation_id == conv.id,
                                                                   ExternalMessage.direction == "in").order_by(ExternalMessage.at).limit(1))
        ad = matches(first, phrases) or await by_code(db, first) is not None
        out[f"{conv.channel}: новых переписок"] += 1
        if not ad:
            out[f"{conv.channel}: первое сообщение не рекламный текст"] += 1
            continue
        days[local(at).date().isoformat()] += 1
        out["рекламный текст: всего"] += 1
        lead = await db.get(Lead, contact.lead_id) if contact.lead_id else None
        if contact.student_id and not lead:
            out["рекламный текст: номер ученика или родителя, лид не создан"] += 1
        elif lead is None:
            out["рекламный текст: лида нет (сотрудник или удалён)"] += 1
        elif lead.created_at < start:
            out["рекламный текст: номер уже был лидом раньше"] += 1
        elif lead.source != code:
            out["рекламный текст: лид с другим источником (поменяли вручную)"] += 1
        else:
            out["рекламный текст: лид «таргет»"] += 1
        replied = await db.scalar(select(ExternalMessage.id).where(ExternalMessage.conversation_id == conv.id,
                                                                   ExternalMessage.direction == "out").limit(1))
        if not replied:
            out["рекламный текст: без ответа"] += 1
    print(f"Период {d1} — {d2}. Meta переписок: {meta}. Лидов «таргет» в CRM: {leads}.")
    for k, v in sorted(out.items()):
        print(f"  {k}: {v}")
    print("По дням (рекламный текст):", ", ".join(f"{k[5:]}={v}" for k, v in sorted(days.items())))
    return {"meta": int(meta), "leads": leads, **out}
