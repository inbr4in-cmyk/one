"""The ad campaign of a lead (owner's ТЗ 20.12.2026, «Отчёт таргетолога»).

WhatsApp is not on the Business API, so nothing of the ad comes with the message. Each campaign's ready greeting in Ads
Manager carries a short code, e.g. «Здравствуйте! Хочу на пробный (Я1)». The code in the client's first message gives
the lead its campaign and branch. Without a code: when exactly one campaign runs (for the lead's branch, if it has one),
it is put in («auto»); else the manager picks one in the lead card.
"""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdCampaign, AdInsight, Branch, Lead
from app.services.clock import today
from app.services.target import norm

# a campaign spent nothing for this long: «не крутится»
IDLE_DAYS = 3


def code_norm(code: str | None) -> str:
    """«(Я1)», «я1», « Я 1 » → «я1»: case, brackets and spaces do not matter."""
    return norm(code).replace(" ", "")


def code_in(text: str | None, code: str | None) -> bool:
    c = code_norm(code)
    if not c:
        return False
    words = norm(text).split()
    return c in words or c in {a + b for a, b in zip(words, words[1:])}


async def campaigns(db: AsyncSession) -> list[dict]:
    """Every campaign Meta ever showed, with the school's data: id, name, branch (own or by the name), code, first and
    last day with spend."""
    rows = (await db.execute(select(AdInsight.campaign_id, func.min(AdInsight.day).filter(AdInsight.spend > 0),
                                    func.max(AdInsight.day).filter(AdInsight.spend > 0), func.max(AdInsight.day))
                             .group_by(AdInsight.campaign_id))).all()
    names = {cid: name for cid, name in (await db.execute(
        select(AdInsight.campaign_id, AdInsight.campaign_name).distinct(AdInsight.campaign_id)
        .order_by(AdInsight.campaign_id, AdInsight.day.desc()))).all()}
    own = {c.campaign_id: c for c in await db.scalars(select(AdCampaign))}
    branches = list(await db.scalars(select(Branch).where(Branch.archived_at.is_(None))))
    out = []
    for cid, first, last, seen in rows:
        c = own.get(cid)
        name = names.get(cid) or cid
        out.append({"id": cid, "name": name, "branch_id": c.branch_id if c and c.branch_id else by_name(name, branches),
                    "branch_set": bool(c and c.branch_id), "code": c.code if c else None, "first_day": first, "last_spend": last,
                    "seen": seen, "goal": c.goal if c else None, "creative": c.creative if c else None,
                    "budget": c.budget if c else None, "decision": c.decision if c else None})
    return sorted(out, key=lambda x: (x["last_spend"] or date.min), reverse=True)


def by_name(name: str, branches: list[Branch]) -> int | None:
    """«Янги Шах…» → Янги шахар, «Север…» → Север (the ТЗ's rule), when nobody chose the branch by hand."""
    n = norm(name)
    for key in ("янги", "север"):
        if key in n:
            b = next((b for b in branches if key in b.name.lower()), None)
            if b:
                return b.id
    return None


def idle(c: dict, on: date | None = None) -> bool:
    on = on or today()
    return c["last_spend"] is None or c["last_spend"] < on - timedelta(days=IDLE_DAYS)


async def by_code(db: AsyncSession, text: str | None) -> dict | None:
    if not text:
        return None
    for c in await campaigns(db):
        if c["code"] and code_in(text, c["code"]):
            return c
    for c in await db.scalars(select(AdCampaign).where(AdCampaign.code.is_not(None))):  # a code typed before Meta shows the campaign
        if code_in(text, c.code):
            return {"id": c.campaign_id, "branch_id": c.branch_id, "code": c.code}
    return None


async def running(db: AsyncSession, branch_id: int | None, on: date | None = None) -> list[dict]:
    """Campaigns that spent money on this day or the day before (today's numbers come during the day)."""
    on = on or today()
    out = []
    for c in await campaigns(db):
        if c["last_spend"] and c["last_spend"] >= on - timedelta(days=1) and (branch_id is None or c["branch_id"] in (None, branch_id)):
            out.append(c)
    return out


async def attach(db: AsyncSession, lead: Lead, text: str | None, target_code: str | None) -> None:
    """A new lead from WhatsApp / Instagram: its campaign by the code, else the only campaign running."""
    c = await by_code(db, text)
    if c:
        lead.ad_campaign_id, lead.ad_campaign_how = c["id"], "code"
        if target_code:
            lead.source = target_code  # a campaign's code is an ad's greeting too
        if lead.branch_id is None and c.get("branch_id"):
            from app.modules.crm.service import set_branch

            await set_branch(db, lead, c["branch_id"], None)
        return
    if target_code and lead.source == target_code and not lead.ad_campaign_id:
        live = await running(db, lead.branch_id)
        if len(live) == 1:
            lead.ad_campaign_id, lead.ad_campaign_how = live[0]["id"], "auto"


async def gate_code(db: AsyncSession) -> str | None:
    """The «таргет» source, when there are campaigns to pick from (before Meta's numbers come, nothing is held)."""
    from app.services.target import config

    if not await db.scalar(select(AdInsight.id).limit(1)):
        return None
    return (await config(db))[0]


async def needs_campaign(db: AsyncSession, lead: Lead) -> bool:
    """A «таргет» lead without a campaign stays on «Новая заявка» (ТЗ): the report needs to know where it came from."""
    if lead.ad_campaign_id:
        return False
    code = await gate_code(db)
    return bool(code and lead.source == code)
