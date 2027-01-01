"""The client's chat inside the lead card (owner, 18.12.2026): a lead typed in by hand («ватсап») gets the WhatsApp or
Instagram dialog of the same phone (last 10 digits) when that dialog belongs to nobody yet. Never writes to the client."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExternalContact, Lead


def ten(phone: str | None) -> str | None:
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else None


async def _free_contacts(db: AsyncSession) -> dict[str, list[ExternalContact]]:
    out: dict[str, list[ExternalContact]] = {}
    for c in await db.scalars(select(ExternalContact).where(ExternalContact.lead_id.is_(None), ExternalContact.student_id.is_(None),
                                                           ExternalContact.phone.is_not(None)).order_by(ExternalContact.id)):
        if k := ten(c.phone):
            out.setdefault(k, []).append(c)
    return out


async def link(db: AsyncSession, lead: Lead) -> int:
    """After a lead is created or its phone changed: link the free dialogs of that phone. Returns how many."""
    k = ten(lead.phone)
    if not k or lead.archived_at is not None or lead.student_id:
        return 0
    found = [c for c in await db.scalars(select(ExternalContact).where(
        ExternalContact.lead_id.is_(None), ExternalContact.student_id.is_(None), ExternalContact.phone.like(f"%{k}"))) if ten(c.phone) == k]
    for c in found:
        c.lead_id = lead.id
    if found:
        await db.flush()
    return len(found)


async def backfill(db: AsyncSession, commit: bool) -> None:
    """Job lead-chat-preview|fix: open leads without a dialog get the free dialog of their phone (newest lead wins)."""
    linked = set(await db.scalars(select(ExternalContact.lead_id).where(ExternalContact.lead_id.is_not(None))))
    free = await _free_contacts(db)
    made = []
    for lead in await db.scalars(select(Lead).where(Lead.archived_at.is_(None), Lead.student_id.is_(None), Lead.phone.is_not(None))
                                 .order_by(Lead.id.desc())):
        if lead.id in linked or not (cs := free.pop(ten(lead.phone) or "", None)):
            continue
        for c in cs:
            c.lead_id = lead.id
            made.append((lead, c))
    for lead, c in made:
        print(f"lead #{lead.id} {lead.full_name} ({lead.source}) <- {c.channel} contact {c.id}")
    print(f"{len(made)} dialogs linked", "SAVED" if commit else "(preview, nothing saved)")
    await (db.commit() if commit else db.rollback())
