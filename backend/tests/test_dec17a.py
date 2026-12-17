"""Owner's ТЗ 17.12.2026: the branch admin's dashboard — own branch only, today's trials and purchases, plan, debtors."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Attendance, Group, Lead, Lesson, Room, Student, Task, TaskAssignee
from app.services import crm
from app.services.clock import now, today
from tests.conftest import branch_id, level_id, login, make_staff

YANGI, SEVER = "Янги шахар", "Север"


async def test_branch_dashboard(db, client, owner_h):
    yb, sb = await branch_id(db, YANGI), await branch_id(db, SEVER)
    beg = await level_id(db, "BEG")
    room = await db.scalar(select(Room).where(Room.branch_id == yb))
    adm = await make_staff(db, "branch_admin", [YANGI], "+77090002001", "Админ Янги")
    adm2 = await make_staff(db, "branch_admin", [SEVER], "+77090002002", "Админ Север")
    t = await make_staff(db, "teacher", [YANGI], "+77090002003", "Учитель Ару")
    g = Group(name="Kids-FF2", branch_id=yb, level_id=beg, teacher_id=t.id, room_id=room.id, starts_on=today() - timedelta(days=20))
    db.add(g)
    await db.flush()
    new = await crm.stage_by_code(db, "main", "new")
    booked = await crm.stage_by_code(db, "main", "trial_booked")
    at = now() - timedelta(hours=3)
    trial = Lesson(branch_id=yb, group_id=g.id, level_id=beg, teacher_id=t.id, room_id=room.id, starts_at=at, ends_at=at + timedelta(minutes=80))
    db.add(trial)
    await db.flush()
    came = Lead(full_name="Алихан", age=10, phone="+77011112201", branch_id=yb, pipeline_id=new.pipeline_id, stage_id=booked.id,
                stage_changed_at=now(), source="instagram", trial_lesson_id=trial.id)
    fresh = Lead(full_name="Новый Лид", phone="+77011112202", branch_id=yb, pipeline_id=new.pipeline_id, stage_id=new.id,
                 stage_changed_at=now(), source="whatsapp")
    other = Lead(full_name="Лид Севера", phone="+77011112203", branch_id=sb, pipeline_id=new.pipeline_id, stage_id=new.id,
                 stage_changed_at=now(), source="whatsapp")
    db.add_all([came, fresh, other])
    await db.flush()
    fresh.created_at = now() - timedelta(hours=3)
    db.add(Attendance(lesson_id=trial.id, lead_id=came.id, status="present", marked_by=t.id))
    debtor = Student(full_name="Должник Ученик", branch_id=yb, level_id=beg, status="active", lessons_left=-2, balance_lesson_price=3000)
    db.add(debtor)
    task = Task(title="Позвонить родителю по оплате", creator_id=adm.id, branch_id=yb, due_at=now() - timedelta(days=2), status="new")
    db.add(task)
    await db.flush()
    db.add(TaskAssignee(task_id=task.id, user_id=adm.id))
    await db.commit()

    ah = await login(client, adm.phone)
    # «обещал оплатить» is written in the lead's card
    r = await client.patch(f"/api/crm/leads/{came.id}", headers=ah, json={"buy_on": today().isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["buy_on"] == today().isoformat()

    d = (await client.get("/api/branch-dashboard", headers=ah)).json()
    assert [b["name"] for b in d["branches"]] == [YANGI] and d["can_settings"] is False
    L = d["lists"]
    assert [r["status"] for r in L["today_trials"]["rows"]] == ["Пришёл"]
    assert [r["name"] for r in L["today_buy"]["rows"]] == ["Алихан, 10"]
    names = [r["name"] for r in L["crm_all"]["rows"]]
    assert "Лид Севера" not in names and "Новый Лид" in names
    un = [r for r in L["crm_unprocessed"]["rows"] if r["name"] == "Новый Лид"][0]
    assert un["_red"] is True
    cards = {c["key"]: c for c in d["cards"]}
    assert cards["crm"]["color"] == "red"
    assert [r["name"] for r in L["pay_debtors"]["rows"]] == ["Должник Ученик"] and L["pay_debtors"]["rows"][0]["amount"] == 6000
    assert d["payments"]["debt_sum"] == 6000 and cards["payments"]["color"] == "red"
    assert [r["title"] for r in L["tasks_overdue"]["rows"]] == ["Позвонить родителю по оплате"]
    assert d["plan"]["week"] == (today() - timedelta(days=today().weekday())).isoformat()

    # the other branch's admin sees none of it; asking for Янги is refused
    h2 = await login(client, adm2.phone)
    d2 = (await client.get("/api/branch-dashboard", headers=h2)).json()
    assert not d2["lists"]["pay_debtors"]["rows"] and not d2["lists"]["today_trials"]["rows"]
    assert (await client.get(f"/api/branch-dashboard?branch_id={yb}", headers=h2)).status_code == 403
    # «связались» about the debtor
    r = await client.put("/api/branch-dashboard/marks", headers=ah, json={"kind": "pay", "student_id": debtor.id,
                                                                          "ref": today().strftime("%Y-%m"), "contacted": True, "comment": "оплатит в пятницу"})
    assert r.status_code == 200
    assert (await client.put("/api/branch-dashboard/marks", headers=h2, json={"kind": "pay", "student_id": debtor.id,
                                                                              "ref": today().strftime("%Y-%m"), "contacted": True})).status_code == 404
    # the week's plan of money and the thresholds: the director only
    st = d["settings"] | {"money_week": {str(yb): 600000}}
    assert (await client.put("/api/branch-dashboard/settings", headers=ah, json=st)).status_code == 403
    assert (await client.put("/api/branch-dashboard/settings", headers=owner_h, json=st)).status_code == 200
    d = (await client.get(f"/api/branch-dashboard?branch_id={yb}", headers=owner_h)).json()
    money = next(r for r in d["lists"]["plan_week"]["rows"] if r["key"] == "money")
    assert money["plan"] == 600000
    assert d["lists"]["pay_debtors"]["rows"][0]["contacted"].startswith("Да")
    x = await client.get(f"/api/branch-dashboard/export?list=pay_debtors&branch_id={yb}", headers=owner_h)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    # a teacher has no access
    assert (await client.get("/api/branch-dashboard", headers=await login(client, t.phone))).status_code == 403
