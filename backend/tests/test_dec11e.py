"""«Лид» in the student's card (owner, 11.12.2026): the lead a student came from keeps its whole history; CRM staff only."""
from app.services.crm import stage_by_code
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def test_student_card_shows_the_lead_he_came_from(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77052229011", "Лид Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77052229012", "Лид Учитель")
    sh, th = await login(client, sales.phone), await login(client, teacher.phone)
    r = await client.post("/api/crm/leads", headers=sh, json={"full_name": "Пришёл Лидом", "phone": "+77052229013", "branch_id": bid, "source": "instagram"})
    assert r.status_code == 201, r.text
    lead = r.json()
    r = await client.post(f"/api/crm/leads/{lead['id']}/events", headers=sh, json={"kind": "note", "text": "Хочет вечернюю группу"})
    assert r.status_code == 201, r.text
    paid = await stage_by_code(db, "main", "paid")
    assert (await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": paid.id})).status_code == 200
    r = await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=owner_h, json={})
    assert r.status_code == 200, r.text
    sid = r.json()["student_id"]

    # a sales manager without the «Ученики» section does not open students at all; the office manager does
    assert (await client.get(f"/api/crm/students/{sid}/leads", headers=sh)).status_code == 403
    office = await make_staff(db, "office_manager", [YANGI], "+77052229015", "Лид Офис")
    oh = await login(client, office.phone)
    got = (await client.get(f"/api/crm/students/{sid}/leads", headers=oh)).json()
    assert got["hidden"] == 0 and [x["lead"]["id"] for x in got["items"]] == [lead["id"]]
    item = got["items"][0]
    assert item["stage_name"] == paid.name and item["lead"]["source"] == "instagram"
    texts = [e["text"] for e in item["events"]]
    assert "Хочет вечернюю группу" in texts and any(e["kind"] == "created" for e in item["events"])
    assert all(e["actor_name"] for e in item["events"] if e["actor_id"])
    # the lead card itself still opens after the sale
    assert (await client.get(f"/api/crm/leads/{lead['id']}", headers=sh)).status_code == 200
    # a teacher has no CRM: nothing for him
    assert (await client.get(f"/api/crm/students/{sid}/leads", headers=th)).status_code == 403

    # a student added by hand came without a lead
    r = await client.post("/api/students", headers=owner_h, json={"full_name": "Без Лида", "phone": "+77052229014", "branch_id": bid})
    assert r.status_code == 201, r.text
    assert (await client.get(f"/api/crm/students/{r.json()['id']}/leads", headers=owner_h)).json() == {"items": [], "hidden": 0}
