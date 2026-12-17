"""Owner, 17.12.2026: a lead whose client wrote jumps to the top of its CRM column and shows the unread count."""
from app.services.clock import now
from app.models import Conversation, ExternalContact
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def test_unread_lead_goes_first(db, client):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080001701", "Продажник Чат")
    sh = await login(client, sales.phone)
    ids = []
    for i in range(3):
        r = await client.post("/api/crm/leads", headers=sh, json={"full_name": f"Лид чат {i}", "phone": f"+7701777170{i}", "branch_id": bid})
        ids.append(r.json()["id"])
    old = ids[0]  # the oldest card is at the bottom until its client writes
    c = ExternalContact(channel="whatsapp", external_id="77017771700", phone="+77017771700", lead_id=old)
    db.add(c)
    await db.flush()
    conv = Conversation(contact_id=c.id, channel="whatsapp", branch_id=bid, unread=2, last_inbound_at=now(), last_message_at=now())
    db.add(conv)
    await db.commit()
    board = (await client.get(f"/api/crm/board?branch_id={bid}", headers=sh)).json()
    col = next(x for x in board["columns"] if any(card["id"] == old for card in x["leads"]))
    assert col["leads"][0]["id"] == old and col["leads"][0]["unread"] == 2
    assert col["leads"][0]["conversation_id"] == conv.id
    # opening the chat in the lead card reads it
    assert (await client.get(f"/api/inbox/conversations/{conv.id}/messages", headers=sh)).status_code == 200
    board = (await client.get(f"/api/crm/board?branch_id={bid}", headers=sh)).json()
    card = next(card for x in board["columns"] for card in x["leads"] if card["id"] == old)
    assert card["unread"] == 0


async def test_ig_check_never_prints_key(monkeypatch):
    import httpx

    from app.core.config import get_settings
    from app.services import meta

    s = get_settings()
    monkeypatch.setattr(s, "ig_access_token", "EAAsecretTOKEN123")
    monkeypatch.setattr(s, "ig_page_id", "17841400000000000")
    monkeypatch.setattr(meta, "ig_token", lambda: "EAAsecretTOKEN123")

    async def fake_get(self, url, params=None, headers=None):
        if url.endswith("/stories"):
            return httpx.Response(400, json={"error": {"message": "bad EAAsecretTOKEN123", "code": 10}})
        if url.endswith("/media"):
            return httpx.Response(200, json={"data": [{"timestamp": "2026-12-16T10:00:00+0000", "media_product_type": "REELS"}]})
        if url.endswith("/insights"):
            return httpx.Response(200, json={"data": [{"name": "reach"}]})
        if "business_discovery" in (params or {}).get("fields", ""):
            return httpx.Response(200, json={"business_discovery": {"media_count": 5, "media": {"data": []}}})
        return httpx.Response(200, json={"username": "1eng.kz", "media_count": 10})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    out = "\n".join(await meta.ig_check(["1eng.ielts"]))
    assert "EAAsecretTOKEN123" not in out and "stories: HTTP 400 FAIL code=10" in out
    assert "media: OK 1 items" in out and "business_discovery @1eng.ielts: OK" in out
