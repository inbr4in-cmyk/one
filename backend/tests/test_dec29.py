"""Owner's ТЗ «креативы в блоке Реклама» (26.12.2026): library, approval, ads ↔ creatives, lead's creative, results, signals."""
from datetime import time, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import (AdAdInsight, AdCreative, AdInsight, ExternalContact, FxRate, Lead, Role, Task, UserRole)
from app.modules.inbox.service import receive
from app.services import creatives as cr
from app.services.clock import at_local, now, today
from tests.conftest import branch_id, login, make_staff


def test_codes():
    assert cr.make_code(3, __import__("datetime").date(2026, 12, 28)) == "К3-2812"
    assert cr.codes_in("Здравствуйте! Хочу на пробный (Я1-К3-2812)") == ["к3-2812"]
    assert cr.codes_in("(C1-K3-2812)") == ["к3-2812"]  # Latin letters
    assert cr.code_key("K3_2812") == "к3-2812"
    assert cr.codes_in("Хочу на пробный (Я1)") == []


async def _target(db, phone="+77015553100"):
    u = await make_staff(db, "sales", ["Янги шахар"], phone, "Таргетолог Тест")
    role = Role(code="role_target_t", name="Таргетолог")
    db.add(role)
    await db.flush()
    from app.models.identity import RolePermission
    db.add(RolePermission(role_id=role.id, module="ads", action="view", scope="network"))
    db.add(UserRole(user_id=u.id, role_id=role.id))
    await db.commit()
    return u


async def test_creatives_flow(db, client, owner_h):
    code = (await client.post("/api/crm/sources", headers=owner_h, json={"name": "Таргет"})).json()["code"]
    t = today()
    week = cr.monday(t)
    yangi = await branch_id(db, "Янги шахар")
    tg = await _target(db)
    th = await login(client, tg.phone)

    body = {"week": str(week), "audience": "Дети", "hook": "Хук", "text_ru": "Текст [уточнить у директора]", "text_kk": "Мәтін"}
    r = await client.post("/api/ads/creatives", headers=th, json={**body, "status": "review"})
    assert r.status_code == 201, r.text
    c1 = r.json()
    assert c1["code"] == cr.make_code(1, week) and c1["status"] == "review" and c1["unsure"] is True
    assert (await client.post("/api/ads/creatives", headers=th, json={**body, "num": 1})).status_code == 409

    # The targetologist can't approve; the director can't approve «[уточнить» or without a banner
    assert (await client.post(f"/api/ads/creatives/{c1['id']}/decide", headers=th, json={"approve": True})).status_code == 403
    r = await client.post(f"/api/ads/creatives/{c1['id']}/decide", headers=owner_h, json={"approve": True})
    assert r.status_code == 400 and "уточнить" in r.text
    await client.patch(f"/api/ads/creatives/{c1['id']}", headers=th, json={"text_ru": "Текст готов"})
    r = await client.post(f"/api/ads/creatives/{c1['id']}/decide", headers=owner_h, json={"approve": True})
    assert r.status_code == 400 and "баннер" in r.text.lower()
    await client.patch(f"/api/ads/creatives/{c1['id']}", headers=th, json={"banner_url": "https://canva.com/x"})
    r = await client.post(f"/api/ads/creatives/{c1['id']}/decide", headers=owner_h, json={"approve": True, "comment": "Хорошо"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    # An approved creative that is changed goes back to «На одобрении»
    r = await client.patch(f"/api/ads/creatives/{c1['id']}", headers=th, json={"hook": "Новый хук"})
    assert r.json()["status"] == "review"
    await client.post(f"/api/ads/creatives/{c1['id']}/decide", headers=owner_h, json={"approve": True})

    # Ads: one named by the code ties itself; another stays red; only an approved creative can be tied
    db.add_all([
        AdInsight(day=t, campaign_id="c1", campaign_name="Янги Шахар Kids", currency="USD", spend=Decimal("15"), impressions=1000,
                  reach=900, clicks=50, link_clicks=40, results=5, synced_at=now()),
        AdAdInsight(day=t, ad_id="a1", ad_name=f"{c1['code']} дети", adset_name="g1", campaign_id="c1", spend=Decimal("10"),
                    impressions=700, reach=200, clicks=30, link_clicks=20, results=3, synced_at=now()),
        AdAdInsight(day=t, ad_id="a2", ad_name="2", adset_name="g1", campaign_id="c1", spend=Decimal("5"), impressions=300,
                    reach=250, clicks=20, link_clicks=20, results=2, synced_at=now()),
        FxRate(day=t - timedelta(days=3), code="USD", kzt=Decimal("500"), synced_at=now()),
    ])
    await db.commit()
    await client.put("/api/ads/target-report/campaigns/c1", headers=owner_h, json={"code": "Я1"})
    ads = {a["ad_id"]: a for a in (await client.get("/api/ads/creatives/ads", headers=th)).json()["items"]}
    assert ads["a1"]["creative_id"] == c1["id"] and ads["a1"]["how"] == "auto" and ads["a2"]["creative_id"] is None
    c2 = (await client.post("/api/ads/creatives", headers=th, json={**body, "text_ru": "Другой"})).json()
    assert (await client.put("/api/ads/creatives/ads/a2", headers=th, json={"creative_id": c2["id"]})).status_code == 400

    # The lead: campaign + creative by the code; only the campaign's code: no creative
    await receive(db, channel="whatsapp", external_id="77015553001", message_id="m1", text=f"Хочу на пробный (Я1-{c1['code']})",
                  name="Клиент", phone="77015553001")
    await receive(db, channel="whatsapp", external_id="77015553002", message_id="m2", text="Хочу на пробный (Я1)", name="Клиент 2",
                  phone="77015553002")
    await db.commit()
    leads = {}
    for ext in ("77015553001", "77015553002"):
        c = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == ext))
        leads[ext] = await db.get(Lead, c.lead_id)
    a, b = leads["77015553001"], leads["77015553002"]
    assert (a.source, a.ad_campaign_id, a.ad_creative_id, a.ad_creative_how, a.branch_id) == (code, "c1", c1["id"], "code", yangi)
    assert (b.ad_campaign_id, b.ad_creative_id) == ("c1", None)

    # Results: creatives + «без креатива» + «не определён» = the summary of the same days
    q = f"date_from={t}&date_to={t}"
    res = (await client.get(f"/api/ads/creatives/results?{q}", headers=th)).json()
    row = next(r for r in res["rows"] if r["creative_id"] == c1["id"])
    assert row["spend_usd"] == 10 and row["leads"] == 1 and row["freq"] == 3.5 and row["hint"] == "few"
    noad = next(r for r in res["extra"] if r["kind"] == "noad")
    none = next(r for r in res["extra"] if r["kind"] == "none")
    assert noad["spend_usd"] == 5 and none["leads"] == 1
    s = (await client.get(f"/api/ads/target-report?screen=summary&{q}", headers=owner_h)).json()["total"]
    assert row["spend"] + noad["spend"] == s["spend"] and row["leads"] + none["leads"] == s["leads"]
    r = await client.put(f"/api/ads/creatives/{c1['id']}/decision", headers=th, json={"week": str(t), "decision": "extend", "note": "ок"})
    assert r.status_code == 200
    assert (await client.get(f"/api/ads/creatives/results?{q}&export=true", headers=th)).status_code == 200

    # Settings: shares must sum to 100; only the director
    cfg = {"audiences": ["Пробный урок", "Дети", "Подростки", "Взрослые вечер"],
           "aud_shares": {"Пробный урок": 30, "Дети": 25, "Подростки": 20, "Взрослые вечер": 20}}
    assert (await client.put("/api/ads/creatives/settings", headers=owner_h, json=cfg)).status_code == 400
    cfg["aud_shares"]["Взрослые вечер"] = 25
    assert (await client.put("/api/ads/creatives/settings", headers=th, json=cfg)).status_code == 403
    r = await client.put("/api/ads/creatives/settings", headers=owner_h, json=cfg)
    assert r.status_code == 200 and r.json()["budget_usd"] == 700

    # Signals: frequency 3.5 > 3, a spending ad without a creative; one task a day per signal
    keys = {x["key"] for x in await cr.signals(db, t)}
    assert "freq:a1" in keys and "noad:a2" in keys
    tt = at_local(t, time(11, 0))
    n = await cr.tick(db, tt)
    await db.commit()
    # one task «Сигналы рекламы» with every signal listed (not one task per ad), not twice a day
    assert n >= 1 and await cr.tick(db, tt + timedelta(hours=1)) == 0
    tasks = list(await db.scalars(select(Task).where(Task.auto_kind == "ad_signal")))
    sig = [x for x in tasks if x.title.startswith("Сигналы рекламы")]
    assert len(sig) == 1 and "id a2" in sig[0].description and "частота" in sig[0].description
    # the next day's task replaces yesterday's open one
    assert await cr.tick(db, tt + timedelta(days=1)) >= 1
    await db.commit()
    for x in tasks:
        await db.refresh(x)
    assert all(x.status == "cancelled" for x in tasks)


async def test_connector_creative_is_always_for_approval(db, client, owner_h):
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    week = cr.monday(today())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://ai.internal") as c:
        r = await c.post("/api/ads/creatives", headers=owner_h, json={"week": str(week), "audience": "Дети", "text_ru": "x",
                                                                       "banner_url": "https://x.y/z", "status": "draft"})
        assert r.status_code == 201 and r.json()["status"] == "review" and r.json()["via_ai"] is True
        assert (await c.post(f"/api/ads/creatives/{r.json()['id']}/decide", headers=owner_h, json={"approve": True})).status_code == 403
    assert await db.scalar(select(AdCreative.via_ai).where(AdCreative.id == r.json()["id"])) is True
