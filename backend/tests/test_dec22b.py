"""Owner's ТЗ 20.12.2026: «Отчёт таргетолога» in «Реклама» and the ad campaign of a lead."""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import AdInsight, AuditLog, ExternalContact, FxRate, Lead, Payment, Role, Student, UserRole
from app.models.identity import RolePermission
from app.modules.inbox.service import receive
from app.services import crm as crm_svc
from app.services.ad_campaigns import code_in
from app.services.clock import now, today
from tests.conftest import branch_id, login, make_staff


def test_code_is_found_without_case_brackets_and_spaces():
    assert code_in("Здравствуйте! Хочу на пробный (Я1)", "Я1")
    assert code_in("хочу на пробный я 1", "(я1)")
    assert not code_in("Хочу на пробный Я12", "Я1")
    assert not code_in("Хочу", None)


async def _lead(db, ext: str, text: str) -> Lead:
    await receive(db, channel="whatsapp", external_id=ext, message_id=f"m-{ext}", text=text, name="Клиент", phone=ext)
    await db.commit()
    c = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == ext))
    return await db.get(Lead, c.lead_id)


async def test_target_report(db, client, owner_h):
    code = (await client.post("/api/crm/sources", headers=owner_h, json={"name": "Таргет"})).json()["code"]
    t = today()
    yangi, sever = await branch_id(db, "Янги шахар"), await branch_id(db, "Север")
    db.add_all([
        AdInsight(day=t, campaign_id="c1", campaign_name="Янги Шахар Kids", currency="USD", spend=Decimal("10"), impressions=1000,
                  reach=900, clicks=50, link_clicks=40, results=5, synced_at=now()),
        AdInsight(day=t - timedelta(days=5), campaign_id="c2", campaign_name="Север IELTS", currency="USD", spend=Decimal("4"),
                  impressions=200, reach=150, clicks=10, link_clicks=8, results=1, synced_at=now()),
        FxRate(day=t - timedelta(days=10), code="USD", kzt=Decimal("500"), synced_at=now()),
    ])
    await db.commit()

    # The code table: unique codes, whatever the case and brackets
    assert (await client.put("/api/ads/target-report/campaigns/c1", headers=owner_h, json={"code": "Я1"})).status_code == 200
    r = await client.put("/api/ads/target-report/campaigns/c2", headers=owner_h, json={"code": "(я1)"})
    assert r.status_code == 400
    assert (await client.put("/api/ads/target-report/campaigns/zz", headers=owner_h, json={"code": "Z1"})).status_code == 404

    # The code in the first message gives the campaign and the branch (by the campaign's name)
    a = await _lead(db, "77015552001", "Здравствуйте! Хочу на пробный (Я1)")
    assert (a.source, a.ad_campaign_id, a.ad_campaign_how, a.branch_id) == (code, "c1", "code", yangi)
    # No code, an ad's text: the only campaign running now is put in
    b = await _lead(db, "77015552002", "Здравствуйте! Хочу записаться на бесплатный пробный урок")
    assert (b.source, b.ad_campaign_id, b.ad_campaign_how) == (code, "c1", "auto")
    other = await _lead(db, "77015552003", "Сколько стоит?")
    assert other.ad_campaign_id is None

    # A «таргет» lead without a campaign stays on «Новая заявка» until the manager picks one
    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Без кода", "phone": "+77015552004", "source": code,
                                                                  "branch_id": sever})
    c = r.json()
    assert c["needs_campaign"] is True
    contacted = await crm_svc.stage_by_code(db, "main", "contacted")
    r = await client.post(f"/api/crm/leads/{c['id']}/stage", headers=owner_h, json={"stage_id": contacted.id})
    assert r.status_code == 400 and "кампанию" in r.text
    assert (await client.patch(f"/api/crm/leads/{c['id']}", headers=owner_h, json={"ad_campaign_id": "nope"})).status_code == 404
    r = await client.patch(f"/api/crm/leads/{c['id']}", headers=owner_h, json={"ad_campaign_id": "c2"})
    assert r.status_code == 200 and r.json()["ad_campaign_how"] == "manual" and r.json()["needs_campaign"] is False
    assert (await client.post(f"/api/crm/leads/{c['id']}/stage", headers=owner_h, json={"stage_id": contacted.id})).status_code == 200

    # Booked, refused (not a target lead), paid
    booked = await crm_svc.stage_by_code(db, "main", "trial_booked")
    lost = await crm_svc.stage_by_code(db, "main", "lost")
    assert (await client.post(f"/api/crm/leads/{a.id}/stage", headers=owner_h, json={"stage_id": booked.id})).status_code == 200
    r = await client.post(f"/api/crm/leads/{b.id}/stage", headers=owner_h, json={"stage_id": lost.id, "lost_kind": "far"})
    assert r.status_code == 200, r.text
    st = Student(full_name="Ученик А", branch_id=yangi)
    db.add(st)
    await db.flush()
    owner_id = (await db.scalar(select(UserRole.user_id).join(Role).where(Role.code == "owner")))
    db.add(Payment(student_id=st.id, branch_id=yangi, category="course", amount=Decimal("30000"), discount=0, lessons=12,
                   lesson_price=Decimal("2500"), method="cash", received_by=owner_id, paid_at=now(), refunded=0))
    lead_a = await db.get(Lead, a.id)
    lead_a.student_id = st.id
    await db.commit()

    q = f"date_from={t - timedelta(days=6)}&date_to={t}"
    r = await client.get(f"/api/ads/target-report?screen=summary&{q}", headers=owner_h)
    assert r.status_code == 200, r.text
    s = r.json()
    tot = s["total"]
    assert (tot["spend_usd"], tot["spend"], tot["results"]) == (14.0, 7000, 6)
    assert (tot["leads"], tot["targeted"], tot["booked"], tot["paid"], tot["revenue"]) == (3, 2, 1, 1, 30000)
    assert tot["cpl"] == round(7000 / 3) and tot["cac"] == 7000 and tot["mismatch"] == 3 and tot["mismatch_red"] is True
    by = {x["branch"]: x for x in s["rows"]}
    assert by["Янги шахар"]["leads"] == 2 and by["Север"]["leads"] == 1 and by["Север"]["spend"] == 2000
    assert {k: s["assigned"][k] for k in ("code", "auto", "manual", "none")} == {"code": 1, "auto": 1, "manual": 1, "none": 0}
    assert [x["id"] for x in s["idle"]] == ["c2"]

    days = (await client.get(f"/api/ads/target-report?screen=days&{q}", headers=owner_h)).json()
    assert len({x["day"] for x in days["rows"]}) == 7  # an empty day is a row of zeros
    empty = next(x for x in days["rows"] if x["day"] == str(t - timedelta(days=1)))
    assert empty["leads"] == 0 and empty["cpl"] is None
    camps = {x["campaign_id"]: x for x in (await client.get(f"/api/ads/target-report?screen=campaigns&{q}", headers=owner_h)).json()["rows"]}
    assert camps["c1"]["status"] == "active" and camps["c2"]["status"] == "idle" and camps["c1"]["code"] == "Я1"
    one = (await client.get(f"/api/ads/target-report?screen=summary&{q}&campaign_id=c2", headers=owner_h)).json()
    assert one["total"]["leads"] == 1
    r = await client.get(f"/api/ads/target-report?screen=days&{q}&export=true", headers=owner_h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxml")

    m = (await client.get("/api/ads/target-report?screen=summary", headers=owner_h)).json()
    assert m["budget"]["budget_usd"] == 700 and m["budget"]["left_usd"] == round(700 - m["budget"]["spent_usd"], 2)
    assert m["plan"]["rows"][-1]["branch"] == "Итого"

    cfg = (await client.get("/api/ads/target-report?screen=settings", headers=owner_h)).json()
    assert cfg["rate"]["usd"] == 500.0 and len(cfg["unqualified"]) == len(crm_svc.LOST_KINDS)
    assert {x["id"]: x["code"] for x in cfg["campaigns"]} == {"c1": "Я1", "c2": None}

    # The targetologist: codes, his fields, day comments; not the budget, not the branch of a campaign
    tg = await make_staff(db, "branch_admin", ["Янги шахар"], "+77015552100", "Таргетолог")
    await db.execute(UserRole.__table__.delete().where(UserRole.user_id == tg.id))
    role = Role(code="role_target_x", name="Таргетолог")
    role.permissions = [RolePermission(module="ads", action="view", scope="network")]
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=tg.id, role_id=role.id))
    await db.commit()
    h = await login(client, "+77015552100")
    assert (await client.get(f"/api/ads/target-report?screen=days&{q}", headers=h)).status_code == 200
    assert (await client.put("/api/ads/target-report/settings", headers=h, json={"budget_usd": 1, "unqualified": []})).status_code == 403
    assert (await client.put("/api/ads/target-report/campaigns/c2", headers=h, json={"branch_id": yangi})).status_code == 403
    r = await client.put("/api/ads/target-report/campaigns/c2", headers=h, json={"code": "С1", "goal": "Взрослые IELTS"})
    assert r.status_code == 200 and r.json()["goal"] == "Взрослые IELTS"
    r = await client.put("/api/ads/target-report/notes", headers=h, json={"day": str(t), "branch_id": yangi, "campaign_id": "c1",
                                                                          "text": "Сменили креатив"})
    assert r.status_code == 200
    days = (await client.get(f"/api/ads/target-report?screen=days&{q}", headers=h)).json()
    assert any(x["note"] == "Сменили креатив" for x in days["rows"])
    assert await db.scalar(select(AuditLog.id).where(AuditLog.action == "ad_report.note"))

    # The owner changes the rule: only «Не клиент» makes a lead not a target one
    r = await client.put("/api/ads/target-report/settings", headers=owner_h, json={"budget_usd": 650, "unqualified": ["not_client"]})
    assert r.status_code == 200 and r.json()["budget_usd"] == 650
    assert (await client.get(f"/api/ads/target-report?screen=summary&{q}", headers=owner_h)).json()["total"]["targeted"] == 3

    # A branch admin: the summary and campaigns of his branch only
    await make_staff(db, "branch_admin", ["Север"], "+77015552101")
    await db.commit()
    h = await login(client, "+77015552101")
    assert (await client.get(f"/api/ads/target-report?screen=days&{q}", headers=h)).status_code == 403
    s = (await client.get(f"/api/ads/target-report?screen=summary&{q}", headers=h)).json()
    assert [x["branch"] for x in s["rows"]] == ["Север"] and s["total"]["leads"] == 1
    assert (await client.get(f"/api/ads/target-report?screen=summary&{q}&branch_id={yangi}", headers=h)).status_code == 403
    assert (await client.put("/api/ads/target-report/notes", headers=h, json={"day": str(t), "text": "x"})).status_code == 403

    # Why Meta counts more conversations than the CRM has target leads: numbers only
    from app.services.ad_gap import run

    gap = await run(db, t - timedelta(days=6), t)
    assert gap["meta"] == 6 and gap["leads"] == 3 and gap["рекламный текст: лид «таргет»"] == 2


async def test_lead_campaign_list_for_crm(client, owner_h, db):
    db.add(AdInsight(day=today(), campaign_id="c9", campaign_name="Север Kids", currency="USD", spend=Decimal("1"), impressions=1,
                     reach=1, clicks=0, link_clicks=0, results=0, synced_at=now()))
    await db.commit()
    r = await client.get("/api/crm/ad-campaigns", headers=owner_h)
    assert r.status_code == 200 and r.json()[0]["id"] == "c9" and r.json()[0]["idle"] is False
