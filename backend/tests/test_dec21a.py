"""Owner, 21.12.2026: a lead whose first WhatsApp/Instagram message is an ad's ready text gets the source «Таргет»."""
from sqlalchemy import select

from app.models import ExternalContact, Lead, LeadEvent
from app.modules.inbox.service import receive
from app.services import target
from tests.conftest import login, make_staff


def test_matching_ignores_case_emoji_and_punctuation():
    ph = target.DEFAULT_PHRASES
    assert target.matches("Здравствуйте! 🇬🇧 Хочу записаться на бесплатный пробный урок", ph)
    assert target.matches("здравствуйте, хочу узнать подробнее о курсе английского!!", ph)
    assert not target.matches("Хочу записаться на бесплатный пробный урок!", ph)
    assert not target.matches("Здравствуйте, сколько стоит?", ph)


async def _lead(db, ext: str, text: str) -> Lead:
    await receive(db, channel="whatsapp", external_id=ext, message_id=f"m-{ext}", text=text, name="Клиент", phone=ext)
    await db.commit()
    c = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == ext))
    return await db.get(Lead, c.lead_id)


async def test_new_lead_and_backfill(db, client, owner_h):
    r = await client.post("/api/crm/sources", headers=owner_h, json={"name": "Таргет"})
    code = r.json()["code"]
    lead = await _lead(db, "77015551001", "Здравствуйте! Хочу узнать подробнее о курсе английского")
    assert lead.source == code
    other = await _lead(db, "77015551002", "Добрый день, есть курсы для детей?")
    assert other.source == "whatsapp"

    # Owner edits the list; an older lead is corrected by the job, a manual source is never touched.
    await make_staff(db, "branch_admin", ["Янги шахар"], "+77015550911")
    h = await login(client, "+77015550911")
    assert (await client.put("/api/crm/target", headers=h, json={"source": None, "phrases": []})).status_code == 403
    r = await client.put("/api/crm/target", headers=owner_h,
                         json={"source": code, "phrases": ["Добрый день, есть курсы для детей", "Добрый день, есть курсы для детей!", ""]})
    assert r.status_code == 200 and r.json() == {"source": code, "phrases": ["Добрый день, есть курсы для детей"]}
    manual = await _lead(db, "77015551003", "Добрый день, есть курсы для детей?")
    assert manual.source == code
    manual.source = "referral"
    other.source = "whatsapp"
    await db.commit()
    assert (await target.backfill(db, False))["changed"] == 1
    await db.refresh(other)
    assert other.source == "whatsapp"
    assert (await target.backfill(db, True))["changed"] == 1
    await db.refresh(other)
    await db.refresh(manual)
    assert other.source == code and manual.source == "referral"
    assert await db.scalar(select(LeadEvent.id).where(LeadEvent.lead_id == other.id, LeadEvent.text.like("Источник: Таргет%")))
