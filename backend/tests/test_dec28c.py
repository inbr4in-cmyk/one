"""Birthday greetings (owner's ТЗ 26.12.2026): chats for current students, WhatsApp tasks for the office, gifts, «Не поздравлять»."""
from datetime import date, time, timedelta

from sqlalchemy import func, select

from app.models import BirthdayCase, ChatMessage, Student, Task
from app.models.work import TaskStatus
from app.services import birthdays as bd
from app.services.clock import at_local, local, now
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


def _next(weekday: int) -> date:
    d = local(now()).date() + timedelta(days=1)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def _born(day: date, years: int) -> str:
    return bd.birthday_in(day, day.year - years).isoformat()


async def _student(db, client, h, bid, name, phone, born, status="active", guardians=None):
    r = await client.post("/api/students", headers=h, json={"full_name": name, "phone": phone, "branch_id": bid, "birth_date": born,
                                                           "guardians": guardians or []})
    assert r.status_code == 201, r.text
    s = await db.get(Student, r.json()["id"])
    s.status = status
    await db.commit()
    return r.json()


def test_names_and_days():
    assert bd.first_name("Серікова Айгерім") == "Айгерім"
    assert bd.first_name("Тимур Иванов") == "Тимур"
    assert bd.first_name("Иванов") is None
    assert bd.birthday_in(date(2012, 2, 29), 2027) == date(2027, 2, 28)
    assert "прошедшим" in bd.text_for(bd.DEFAULT, "student", "ru", "Аня", None, True)
    assert "өткен" in bd.text_for(bd.DEFAULT, "student", "kk", "Аня", None, True)
    assert "10%" in bd.text_for(bd.DEFAULT, "gift_adult", "ru", "Аня", date(2027, 1, 1), False)


async def test_birthday_flow(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    office = await make_staff(db, "office_manager", [YANGI], "+77015550301", "Офис Менеджер")
    mgr = await make_staff(db, "sales", [YANGI], "+77015550302", "Менеджер Продаж")
    day = _next(1)  # a Tuesday
    kid = await _student(db, client, owner_h, bid, "Серікова Айгерім", "+77051110001", _born(day, 10),
                         guardians=[{"full_name": "Серікова Ана", "phone": "+77051110002", "relation": "мама"}])
    former = await _student(db, client, owner_h, bid, "Иванов Тимур", "+77051110003", _born(day, 25), status="left")
    quiet = await _student(db, client, owner_h, bid, "Петров Олжас", "+77051110004", _born(day, 30))
    r = await client.patch(f"/api/students/{quiet['id']}", headers=owner_h, json={"no_greet": True})
    assert r.status_code == 200 and r.json()["no_greet"] is True
    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Ахметова Сая", "phone": "+77051110005", "branch_id": bid,
                                                                  "source": "whatsapp"})
    lead = r.json()
    r = await client.patch(f"/api/crm/leads/{lead['id']}", headers=owner_h, json={
        "assignee_id": mgr.id, "child_name": "Әлихан", "birth_date": _born(day, 7)})
    assert r.status_code == 200 and r.json()["child_name"] == "Әлихан", r.text

    t = at_local(day, time(10, 30))
    assert (await bd.tick(db, t))["skipped"] == "off"
    mh = await login(client, mgr.phone)
    cfg = {"enabled": True, "branch_ids": [bid]}
    assert (await client.put("/api/birthdays/settings", headers=mh, json=cfg)).status_code == 403
    assert (await client.put("/api/birthdays/settings", headers=owner_h, json=cfg)).status_code == 200

    out = await bd.tick(db, t)
    await db.commit()
    assert out["chats"] == 2 and out["tasks"] == 3, out  # the student and the mother; three people, not the quiet one
    again = await bd.tick(db, t + timedelta(minutes=10))
    await db.commit()
    assert again["chats"] == 0 and again["tasks"] == 0
    assert await db.scalar(select(func.count()).select_from(BirthdayCase).where(BirthdayCase.ref_id == quiet["id"])) == 0
    assert await db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.text.contains("Айгерім"))) == 2

    cases = {(c.kind, c.ref_id): c for c in await db.scalars(select(BirthdayCase))}
    k, f, ld = cases[("student", kid["id"])], cases[("student", former["id"])], cases[("lead", lead["id"])]
    assert k.assignee_id == office.id and f.assignee_id == office.id and ld.assignee_id == mgr.id
    assert {r["who"] for r in k.recipients} == {"parent", "student"}
    assert f.recipients[0]["kind"] == "gift_adult" and "10%" in f.recipients[0]["texts"]["ru"] and "Тимур" in f.recipients[0]["texts"]["ru"]
    assert ld.recipients[0]["kind"] == "gift_parent" and "Әлихан" in ld.recipients[0]["texts"]["ru"]
    task = await db.get(Task, k.task_id)
    assert task.link_type == "birthday" and "Серікова Айгерім" in task.title

    oh = await login(client, office.phone)
    assert (await client.post(f"/api/birthdays/{k.id}/mark", headers=mh, json={"key": "s", "sent": True})).status_code == 404
    lst = (await client.get(f"/api/birthdays?date_from={day}&date_to={day}", headers=oh)).json()["items"]
    assert {x["id"] for x in lst} == {k.id, f.id}
    for rec in k.recipients:
        r = await client.post(f"/api/birthdays/{k.id}/mark", headers=oh, json={"key": rec["key"], "sent": rec["who"] == "student",
                                                                               "fail": None if rec["who"] == "student" else "нет WhatsApp"})
        assert r.status_code == 200, r.text
    assert r.json()["status"] == "done"
    await db.refresh(task)
    assert task.status == TaskStatus.DONE
    r = await client.post(f"/api/birthdays/{f.id}/mark", headers=oh, json={"key": "s", "sent": True})
    assert r.json()["discount_until"] == (day + timedelta(days=14)).isoformat()
    card = (await client.get(f"/api/students/{former['id']}", headers=owner_h)).json()
    assert card["gift_until"] == (day + timedelta(days=14)).isoformat()

    # 12:00 the manager is reminded, 18:00 the director
    assert (await bd.tick(db, at_local(day, time(12, 5))))["reminded"] == 1
    assert (await bd.tick(db, at_local(day, time(18, 5))))["reminded"] == 1
    await db.commit()
    assert (await client.get("/api/birthdays/upcoming", headers=mh)).status_code == 403
    assert (await client.get("/api/birthdays/missing", headers=oh)).status_code == 200


async def test_sunday_birthday_on_monday(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    await make_staff(db, "office_manager", [YANGI], "+77015550311", "Офис Менеджер")
    monday = _next(0)
    sunday = monday - timedelta(days=1)
    s = await _student(db, client, owner_h, bid, "Касымов Ерлан", "+77051110011", _born(sunday, 20))
    await client.put("/api/birthdays/settings", headers=owner_h, json={"enabled": True})
    out = await bd.tick(db, at_local(sunday, time(10, 30)))
    await db.commit()
    assert out["chats"] == 1 and out["tasks"] == 0  # no tasks on Sunday
    out = await bd.tick(db, at_local(monday, time(9, 5)))
    await db.commit()
    assert out["tasks"] == 1
    case = await db.scalar(select(BirthdayCase).where(BirthdayCase.ref_id == s["id"]))
    assert case.late and "прошедшим" in case.recipients[0]["texts"]["ru"]
    task = await db.get(Task, case.task_id)
    assert task.title.startswith("Поздравить с прошедшим")
