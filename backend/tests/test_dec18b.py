"""Owner, 18.12.2026: call recordings only for the administrator; the lead card shows the client's dialog to every
manager who may open the lead, and a lead typed in by hand gets the free WhatsApp dialog of its phone."""
from sqlalchemy import select

from app.models import Conversation, ExternalContact, Lead
from tests.conftest import branch_id, login, make_staff
from tests.test_crm_inbox import signed, wa_payload


async def test_sales_hear_no_recordings(db, client, owner_h):
    from datetime import UTC, datetime
    from app.models import PhoneCall
    c = PhoneCall(external_id="g-9", started_at=datetime.now(UTC), incoming=True, phone="+77010000000", disposition="ANSWER",
                  answered=True, waitsec=3, billsec=40)
    db.add(c)
    s = await make_staff(db, "sales", ["Янги шахар"], "+77080009101", "Продажник")
    await db.commit()
    h = await login(client, s.phone)
    assert (await client.get(f"/api/crm/calls/record?call_id={c.id}", headers=h)).status_code == 403


async def test_lead_chat_for_every_manager_and_link_by_phone(db, client, owner_h):
    bid = await branch_id(db, "Янги шахар")
    # a client wrote on WhatsApp; the dialog went to a lead; another manager of the branch opens that lead
    body, hd = signed(wa_payload("77011119988", "wamid.x1", "Сәлем"))
    await client.post("/api/webhooks/meta", content=body, headers=hd)
    conv = await db.scalar(select(Conversation))
    lead = await db.scalar(select(Lead))
    lead.branch_id = bid
    s = await make_staff(db, "sales", ["Янги шахар"], "+77080009102", "Менеджер Два")
    await db.commit()
    h = await login(client, s.phone)
    card = (await client.get(f"/api/crm/leads/{lead.id}", headers=h)).json()["lead"]
    assert card["conversation_id"] == conv.id
    assert (await client.get(f"/api/inbox/conversations/{conv.id}", headers=h)).status_code == 200
    # a contact nobody owns (the lead was removed from it) is linked when a manager types the lead by hand
    c = await db.scalar(select(ExternalContact))
    c.lead_id = None
    lead.archived_at = lead.created_at
    await db.commit()
    r = await client.post("/api/crm/leads", headers=h, json={"full_name": "Қолмен лид", "phone": "+7 701 111 99 88",
                                                             "branch_id": bid, "source": "whatsapp"})
    assert r.status_code == 201, r.text
    assert r.json()["conversation_id"] == conv.id
    from app.services import lead_chat
    await lead_chat.backfill(db, False)
