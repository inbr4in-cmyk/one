"""Owner, 11.12.2026: a free lead waits 15 minutes and stays with its manager; after a trial lesson the teacher writes
the level in a task that then goes to the branch admin."""
from datetime import timedelta

from sqlalchemy import select

from app import jobs
from app.models import Lead, LeadEvent, Lesson, Room, Task
from app.services.clock import now
from tests.conftest import branch_id, level_id, login, make_staff

YANGI = "Янги шахар"


async def test_free_lead_goes_back_to_its_manager_after_15_minutes(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    a = await make_staff(db, "sales", [YANGI], "+77081100001", "Менеджер А")
    ah = await login(client, a.phone)
    lead = (await client.post("/api/crm/leads", headers=ah, json={"full_name": "Свободный", "phone": "+77017110001", "branch_id": bid})).json()
    row = await db.get(Lead, lead["id"])
    row.assignee_id, row.work_due_at = a.id, now() - timedelta(minutes=1)
    await db.flush()
    out = await jobs.lead_control(db)
    assert out["freed"] == 1 and out["returned"] == 0
    await db.refresh(row)
    assert row.free_since is not None
    assert (await jobs.lead_control(db))["returned"] == 0  # the 15 minutes are not over
    row.free_since = now() - timedelta(minutes=16)
    await db.flush()
    assert (await jobs.lead_control(db))["returned"] == 1
    await db.refresh(row)
    assert row.free_since is None and row.assignee_id == a.id and row.work_due_at is None
    assert await db.scalar(select(LeadEvent.id).where(LeadEvent.lead_id == row.id, LeadEvent.meta["free_back"].as_boolean()))
    out = await jobs.lead_control(db)
    assert out["freed"] == 0 and out["returned"] == 0  # it does not become free again by itself


async def test_after_a_trial_the_teacher_writes_the_level_and_the_admin_decides(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77081100011", "Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77081100012", "Учитель")
    admin = await make_staff(db, "branch_admin", [YANGI], "+77081100013", "Админ филиала")
    sh, th, ah = await login(client, sales.phone), await login(client, teacher.phone), await login(client, admin.phone)
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Пробник", "phone": "+77017110011", "branch_id": bid, "age": 20})).json()
    lv = await level_id(db, "ELE")
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "EL-9", "branch_id": bid, "level_id": lv, "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=lv, teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(minutes=30), ends_at=now() + timedelta(minutes=120))
    db.add(lesson)
    await db.flush()
    assert (await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lesson.id})).status_code == 200
    lesson.starts_at = now() - timedelta(minutes=5)
    await db.flush()
    for _ in range(2):  # marking again makes no second task
        r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th,
                             json={"topic": "Тема", "marks": [{"lead_id": lead["id"], "status": "present"}]})
        assert r.status_code == 200, r.text
    tasks = list(await db.scalars(select(Task).where(Task.auto_kind == "trial_level")))
    assert len(tasks) == 1
    tid = tasks[0].id
    t = (await client.get(f"/api/tasks/{tid}", headers=th)).json()
    assert t["kind"] == "trial" and t["trial"]["stage"] == "teacher" and t["trial"]["lead"] == "Пробник"
    assert [x["id"] for x in t["assignees"]] == [teacher.id]
    # it cannot be closed past the verdict
    assert (await client.patch(f"/api/tasks/{tid}", headers=th, json={"status": "done", "result": "готово"})).status_code == 400
    assert (await client.post(f"/api/tasks/{tid}/trial-level", headers=th, json={"level_id": lv, "text": "коротко"})).status_code in (400, 422)
    r = await client.post(f"/api/tasks/{tid}/trial-level", headers=th, json={"level_id": lv, "text": "Читает хорошо, говорит слабо, времена путает."})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["trial"]["stage"] == "admin" and t["trial"]["level_id"] == lv and t["title"].startswith("Определить группу")
    assert [x["id"] for x in t["assignees"]] == [admin.id]
    assert (await client.post(f"/api/tasks/{tid}/trial-level", headers=th, json={"text": "ещё раз отправляю итог"})).status_code in (400, 404)
    r = await client.patch(f"/api/tasks/{tid}", headers=ah, json={"status": "done", "result": "Записать в группу EL-9"})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    notes = [e.text for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead["id"], LeadEvent.meta["trial_level"].as_boolean()))]
    assert any("Читает хорошо" in x for x in notes) and any("EL-9" in x for x in notes)
