"""Owner, 15.12.2026: CRM column «Архив»; «Существующий ученик» for the sales department; «Это сотрудник»."""
from sqlalchemy import select

from app.models import ExternalContact, Lead
from app.modules.inbox import service as inbox
from tests.conftest import branch_id, login, make_staff
from tests.test_core_learning import _student

YANGI = "Янги шахар"


async def _wa(db, phone: str, n: int):
    await inbox.receive(db, channel="whatsapp", external_id=phone.lstrip("+"), message_id=f"m-{phone}-{n}", text="Салем",
                        name="Кто-то", phone=phone)
    await db.commit()
    c = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == phone.lstrip("+")))
    await db.refresh(c)
    return c


async def test_archive_column_and_restore(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080001601", "Продажник Архив")
    sh = await login(client, sales.phone)
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "В архив", "phone": "+77017771601", "branch_id": bid})).json()
    assert (await client.post(f"/api/crm/leads/{lead['id']}/archive", headers=sh)).status_code == 204
    board = (await client.get(f"/api/crm/board?branch_id={bid}", headers=sh)).json()
    last = board["columns"][-1]
    assert last["stage"]["code"] == "archive" and lead["id"] in [x["id"] for x in last["leads"]]
    assert all(lead["id"] not in [x["id"] for x in c["leads"]] for c in board["columns"][:-1])
    contacted = next(c["stage"]["id"] for c in board["columns"] if c["stage"]["code"] == "contacted")
    r = await client.post(f"/api/crm/leads/{lead['id']}/restore", headers=sh, json={"stage_id": contacted})
    assert r.status_code == 200, r.text
    assert r.json()["archived_at"] is None and r.json()["stage_id"] == contacted


async def test_sales_links_an_existing_student(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080001602", "Продажник Ученик")
    sh = await login(client, sales.phone)
    s = await _student(db, client, owner_h, bid, name="Существующий Ученикович", phone="+77051116601")
    found = (await client.get("/api/crm/student-search?q=Ученикович", headers=sh)).json()
    assert [x["id"] for x in found] == [s["id"]] and "phone" not in found[0]
    assert [x["id"] for x in (await client.get("/api/crm/student-search?q=+77051116601", headers=sh)).json()] == [s["id"]]
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Пишет в WA", "phone": "+77017771602", "branch_id": bid})).json()
    r = await client.post(f"/api/crm/leads/{lead['id']}/link-student", headers=sh, json={"student_id": s["id"]})
    assert r.status_code == 200, r.text
    assert (await db.get(Lead, lead["id"])).archived_at is not None
    # merged into a student: stays in the archive
    assert (await client.post(f"/api/crm/leads/{lead['id']}/restore", headers=sh, json={})).status_code == 409


async def test_staff_numbers_make_no_leads(db, client, owner_h):
    sales = await make_staff(db, "sales", [YANGI], "+77080001603", "Продажник Сотрудник")
    sh = await login(client, sales.phone)
    # a working employee's own number: no lead at all
    await make_staff(db, "teacher", [YANGI], "+77080001604", "Учитель Пишет")
    c = await _wa(db, "+77080001604", 1)
    assert c.lead_id is None
    # someone else's number: a lead; marked «Это сотрудник» → archived, the next message makes none
    c = await _wa(db, "+77017771603", 1)
    lid = c.lead_id
    assert lid
    assert (await client.post(f"/api/crm/leads/{lid}/staff", headers=sh, json={})).status_code == 204
    assert (await db.get(Lead, lid)).archived_at is not None
    c = await _wa(db, "+77017771603", 2)
    assert c.lead_id is None
    rows = (await client.get("/api/crm/not-leads", headers=sh)).json()
    row = next(x for x in rows if x["phone"] == "+77017771603")
    assert (await client.delete(f"/api/crm/not-leads/{row['id']}", headers=sh)).status_code == 204
    c = await _wa(db, "+77017771603", 3)
    assert c.lead_id and c.lead_id != lid


async def test_no_trial_on_a_final_or_progress_test_day(db, client, owner_h):
    from datetime import timedelta

    from app.models import Group, Lesson, Room, Test, TestSession
    from app.services.clock import now
    from tests.conftest import level_id

    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080001611", "Продажник Тест")
    teacher = await make_staff(db, "teacher", [YANGI], "+77080001612", "Учитель Тест")
    sh = await login(client, sales.phone)
    lvl = await level_id(db, "ELE")
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "FINAL-1", "branch_id": bid, "level_id": lvl,
                                                                 "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid).order_by(Room.capacity.desc()))
    lessons = []
    for d in (1, 3):
        x = Lesson(branch_id=bid, group_id=g["id"], level_id=lvl, teacher_id=teacher.id, room_id=room.id,
                   starts_at=now() + timedelta(days=d), ends_at=now() + timedelta(days=d, hours=1))
        db.add(x)
        lessons.append(x)
    t = Test(kind="final", title="Final ELE", level_id=lvl, max_score=3, scale=[], is_published=True)
    db.add(t)
    await db.flush()
    db.add(TestSession(test_id=t.id, group_id=g["id"], lesson_id=lessons[0].id, branch_id=bid))
    await db.commit()
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Пробный Тест", "phone": "+77017771611", "branch_id": bid})).json()
    r = await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lessons[0].id})
    assert r.status_code == 409 and "Final Test" in r.text
    listed = (await client.get(f"/api/lessons?from={lessons[0].starts_at.date()}&to={lessons[1].starts_at.date() + timedelta(days=1)}&group_id={g['id']}",
                               headers=sh)).json()
    assert {x["id"]: x["trial_block"] for x in listed} == {lessons[0].id: "Final Test", lessons[1].id: None}
    assert (await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lessons[1].id})).status_code == 200


async def test_birthdays_in_the_students_list(db, client, owner_h):
    from datetime import date, timedelta

    from app.models import Student
    from app.services.clock import today

    bid = await branch_id(db, YANGI)
    t0 = today()
    ids = {}
    for name, phone, d in (("ДР Сегодня", "+77051117701", 0), ("ДР Через три", "+77051117702", 3), ("ДР Через сорок", "+77051117703", 40)):
        s = await _student(db, client, owner_h, bid, name=name, phone=phone)
        x = t0 + timedelta(days=d)
        (await db.get(Student, s["id"])).birth_date = date(2015, x.month, min(x.day, 28) if x.month == 2 else x.day)
        ids[name] = s["id"]
    await db.commit()

    async def names(b):
        r = (await client.get(f"/api/students?birthday={b}&q=ДР&limit=50", headers=owner_h)).json()
        return [x["full_name"] for x in r["items"]]
    assert await names("today") == ["ДР Сегодня"]
    assert await names("week") == ["ДР Сегодня", "ДР Через три"]
    row = (await client.get("/api/students?q=ДР Сегодня", headers=owner_h)).json()["items"][0]
    assert row["birth_date"][5:] == t0.isoformat()[5:]
    assert (await client.get("/api/students?birthday=year", headers=owner_h)).status_code == 422
