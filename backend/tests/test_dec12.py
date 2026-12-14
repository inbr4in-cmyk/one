"""Owner, 12.12.2026: «Реклама» on the dashboard by day / 7 / 30 days, with the age split and the way to the payment."""
from datetime import timedelta

from sqlalchemy import select

from tests.conftest import branch_id


async def test_ads_dashboard_day_week_ages_funnel_and_payback(client, db, owner_h, monkeypatch):
    from app.models import AdAgeInsight
    from app.services import meta
    from app.services.clock import today
    from app.services.crm import stage_by_code

    d = today()
    y = d - timedelta(days=1)

    async def fake(since, until, by_age=False, by_ad=False):
        if by_ad:
            return [{"date_start": d.isoformat(), "ad_id": "a1", "ad_name": "Видео 1", "adset_name": "Мамы", "campaign_id": "1",
                     "spend": "7", "impressions": "700", "clicks": "20", "inline_link_clicks": "15",
                     "actions": [{"action_type": "lead", "value": "3"}]},
                    {"date_start": d.isoformat(), "ad_id": "a2", "ad_name": "Видео 2", "adset_name": "Мамы", "campaign_id": "1",
                     "spend": "3", "impressions": "300", "clicks": "10", "inline_link_clicks": "8",
                     "actions": [{"action_type": "lead", "value": "1"}]}]
        if by_age:
            return [{"date_start": d.isoformat(), "age": "18-24", "spend": "4", "impressions": "300", "clicks": "9",
                     "actions": [{"action_type": "lead", "value": "1"}]},
                    {"date_start": d.isoformat(), "age": "25-34", "spend": "6", "impressions": "700", "clicks": "21",
                     "actions": [{"action_type": "lead", "value": "3"}]}]
        return [{"date_start": d.isoformat(), "campaign_id": "1", "campaign_name": "Kids", "account_currency": "USD", "spend": "10",
                 "impressions": "1000", "clicks": "30", "actions": [{"action_type": "lead", "value": "4"}]},
                {"date_start": y.isoformat(), "campaign_id": "1", "campaign_name": "Kids", "account_currency": "USD", "spend": "8",
                 "impressions": "900", "clicks": "20", "actions": [{"action_type": "lead", "value": "2"}]}]

    monkeypatch.setattr(meta, "ads_ready", lambda: True)
    monkeypatch.setattr(meta, "ads_insights", fake)
    r = await client.post("/api/ads/sync", headers=owner_h)
    assert r.status_code == 200 and r.json()["ages"] == 2, r.text
    assert len(list(await db.scalars(select(AdAgeInsight)))) == 2

    # one ad lead today goes all the way to a sale and pays
    bid = await branch_id(db, "Север")
    lead = (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Реклама Лид", "phone": "+77075559901",
                                                                      "source": "instagram", "branch_id": bid})).json()
    from app.models import LeadEvent
    from app.services.clock import now
    for code in ("trial_booked", "trial_done"):  # as the trial picker and the attendance write them
        st = await stage_by_code(db, "main", code)
        db.add(LeadEvent(lead_id=lead["id"], at=now(), kind="stage", meta={"to": st.id}))
    await db.flush()
    st = await stage_by_code(db, "main", "paid")
    assert (await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": st.id})).status_code == 200
    sid = (await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=owner_h, json={})).json()["student_id"]
    from app.models import Payment, User
    boss = await db.scalar(select(User.id).where(User.phone.is_not(None)).limit(1))
    db.add(Payment(student_id=sid, branch_id=bid, amount=25000, discount=0, lessons=8, lesson_price=3125, method="kaspi",
                   received_by=boss, paid_at=now(), refunded=0))
    await db.flush()

    a = (await client.get("/api/ads/dashboard", headers=owner_h)).json()
    assert a["days"] == 1 and a["period"] == [d.isoformat(), d.isoformat()] and a["currency"] == "USD"
    assert a["total"]["spend"] == 10.0 and a["total"]["results"] == 4 and a["total"]["cpl"] == 2.5
    assert a["prev_total"]["spend"] == 8.0 and a["prev_total"]["results"] == 2
    assert a["crm"]["leads"] >= 1 and a["crm"]["trial_booked"] >= 1 and a["crm"]["trial_visited"] >= 1 and a["crm"]["paid"] >= 1
    assert a["crm"]["revenue"] >= 25000 and a["total"]["roas"] is None and a["rate"] is None  # no rate typed: no payback
    assert [g["age"] for g in a["ages"]] == ["18-24", "25-34"] and [g["share"] for g in a["ages"]] == [30, 70]
    assert len(a["series"]) == 14 and a["by_day"] == [] and a["campaigns"][0]["name"] == "Kids"
    vids = a["campaigns"][0]["ads"]  # owner 14.12: each video of the campaign
    assert [v["name"] for v in vids] == ["Видео 1", "Видео 2"] and vids[0]["results"] == 3 and vids[0]["ctr"] == round(100 * 20 / 700, 2)

    assert (await client.put("/api/settings/ads_usd_rate", headers=owner_h, json={"value": 500})).status_code == 204
    w = (await client.get("/api/ads/dashboard?days=7", headers=owner_h)).json()
    assert w["rate"] == 500 and w["total"]["spend"] == 18.0 and len(w["by_day"]) == 7
    assert w["total"]["roas"] == round(w["crm"]["revenue"] / (18.0 * 500), 2)
    assert (await client.get("/api/ads/dashboard?days=30", headers=owner_h)).json()["days"] == 30

    # owner 12.12 «доллар курс делай онлайн»: the National Bank's rate of each day wins over the typed one
    from decimal import Decimal

    from app.services import fx

    async def bank(day, code="USD"):
        return Decimal("500") if day == d else Decimal("400")

    monkeypatch.setattr(fx, "fetch", bank)
    out = await fx.sync(db, 2)
    await db.commit()
    assert out["read"] == 2
    b = (await client.get("/api/ads/dashboard?days=7", headers=owner_h)).json()
    assert b["rate"] == 500 and b["rate_source"] == "nbk" and b["rate_day"] == d.isoformat()
    assert b["total"]["spend_kzt"] == 10 * 500 + 8 * 400 and b["total"]["cpl_kzt"] == round(8200 / 6)
    assert b["total"]["roas"] == round(b["crm"]["revenue"] / 8200, 2)
    assert (await fx.sync(db, 2))["read"] == 1  # a past day is not read again, today is


def test_bank_file_is_read_without_an_xml_parser():
    from decimal import Decimal

    from app.services.fx import parse

    xml = ("<rates><date>12.12.2026</date><item><fullname>ДОЛЛАР США</fullname><title>USD</title><description>520.13</description>"
           "<quant>1</quant></item><item><title>JPY</title><description>34.5</description><quant>10</quant></item></rates>")
    assert parse(xml) == Decimal("520.13") and parse(xml, "JPY") == Decimal("3.45")
    assert parse("<rates></rates>") is None and parse("<item><title>USD</title><description>x</description></item>") is None
