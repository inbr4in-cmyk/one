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



def _fake_graph(monkeypatch, media):
    import httpx

    from app.core.config import get_settings
    from app.services import meta

    s = get_settings()
    monkeypatch.setattr(s, "ig_page_id", "111")
    monkeypatch.setattr(meta, "ig_token", lambda: "EAAsecretTOKEN123")

    async def fake_get(self, url, params=None, headers=None):
        if url.endswith("/111") and params and params.get("fields") == "id,username":
            return httpx.Response(200, json={"id": "111", "username": "1eng.kz"})
        if url.endswith("/stories"):
            if "/222/" in url:
                return httpx.Response(400, json={"error": {"message": "bad EAAsecretTOKEN123", "code": 10}})
            return httpx.Response(200, json={"data": [m for m in media.get("111", []) if m.get("story")]})
        if url.endswith("/media"):
            acc = "111" if "/111/" in url else "222"
            return httpx.Response(200, json={"data": [m for m in media.get(acc, []) if not m.get("story")]})
        if url.endswith("/insights"):
            return httpx.Response(400, json={"error": {"message": "Application does not have permission", "code": 10}})
        if url.endswith("/111"):
            return httpx.Response(200, json={"username": "1eng.kz", "media_count": 10})
        return httpx.Response(400, json={"error": {"message": "bad EAAsecretTOKEN123", "code": 10}})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    return meta


async def test_ig_check_never_prints_key(monkeypatch):
    meta = _fake_graph(monkeypatch, {})
    out = "\n".join(await meta.ig_check(["1eng.studentss"]))
    assert "EAAsecretTOKEN123" not in out and "code=10" in out
    assert "@1eng.kz: OK" in out and "@1eng.studentss (in the content plan): not connected" in out


async def test_content_plan_marks_itself(db, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.plan import ContentPlanItem
    from app.services import content_ig
    from app.modules.content_plan import monday
    from app.services.clock import now, today

    d = today()
    ts = (now() - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    if (now() - timedelta(minutes=5)).astimezone(content_ig.local(now()).tzinfo).date() != d:
        return  # right after midnight the media would fall on yesterday
    media = {"111": [{"id": "1", "media_product_type": "STORY", "timestamp": ts, "permalink": "https://www.instagram.com/stories/1eng.kz/1", "story": True},
                     {"id": "2", "media_product_type": "STORY", "timestamp": ts, "permalink": "https://www.instagram.com/stories/1eng.kz/2", "story": True},
                     {"id": "3", "media_product_type": "REELS", "timestamp": ts, "permalink": "https://www.instagram.com/reel/3"}],
             "222": [{"id": "4", "media_product_type": "FEED", "timestamp": ts, "permalink": "https://www.instagram.com/p/4"}]}
    _fake_graph(monkeypatch, media)
    wk = monday(d)
    rows = [ContentPlanItem(week_start=wk, day=d, position=1, account="@1eng.kz", format="Stories", qty=3, code="S1", topic="t"),
            ContentPlanItem(week_start=wk, day=d, position=2, account="1eng.kz", format="Reels", qty=1, code="R1", topic="t"),
            ContentPlanItem(week_start=wk, day=d, position=3, account="@1eng.ielts", format="Пост", qty=1, code="P1", topic="t"),
            ContentPlanItem(week_start=wk, day=d, position=4, account="@1eng.ielts", format="Reels", qty=1, code="R2", topic="t"),
            ContentPlanItem(week_start=wk, day=d, position=5, account=None, format="Reels", qty=1, code="R3", topic="съёмка")]
    db.add_all(rows)
    await db.commit()
    out = await content_ig.sync(db)
    assert out["changed"] == 2, out
    got = {r.code: r for r in await db.scalars(select(ContentPlanItem).where(ContentPlanItem.code.in_(["S1", "R1", "P1", "R2"])))}
    assert got["S1"].status == "published" and got["S1"].done_qty == 2 and got["S1"].note == content_ig.AUTO
    assert got["R1"].status == "published" and got["R1"].link == "https://www.instagram.com/reel/3"
    assert got["P1"].status == "planned" and got["R2"].status == "planned"  # only @1eng.kz is read
    r3 = await db.scalar(select(ContentPlanItem).where(ContentPlanItem.code == "R3"))
    assert r3.status == "planned"  # no account: never matched
    # stories expire after 24 hours: the count never goes down
    media["111"] = [m for m in media["111"] if not m.get("story")]
    await content_ig.sync(db)
    await db.refresh(got["S1"])
    assert got["S1"].done_qty == 2


async def test_content_backfill_preview_and_fix(db, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.plan import ContentPlanItem
    from app.modules.content_plan import monday
    from app.services import content_ig
    from app.services.clock import at_local, today

    d = today() - timedelta(days=5)
    ts = at_local(d, __import__("datetime").time(12)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    _fake_graph(monkeypatch, {"111": [{"id": "9", "media_product_type": "FEED", "timestamp": ts, "permalink": "https://www.instagram.com/p/9"}]})
    db.add_all([ContentPlanItem(week_start=monday(d), day=d, position=1, account="1eng.kz", format="Карусель", qty=1, code="BF1", topic="t"),
                ContentPlanItem(week_start=monday(d), day=d, position=2, account="1eng.kz", format="Stories", qty=2, code="BF2", topic="t")])
    await db.commit()
    out = await content_ig.sync(db, None, commit=False)
    assert out["changed"] == 1 and out["saved"] is False
    row = await db.scalar(select(ContentPlanItem).where(ContentPlanItem.code == "BF1"))
    assert row.status == "planned"
    await content_ig.sync(db, None)
    rows = {r.code: r for r in await db.scalars(select(ContentPlanItem).where(ContentPlanItem.code.in_(["BF1", "BF2"])))}
    assert rows["BF1"].status == "published" and rows["BF1"].link == "https://www.instagram.com/p/9"
    assert rows["BF2"].status == "planned"  # old stories are not in Instagram's API: left as they are
