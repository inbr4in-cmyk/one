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
    url, mark = f"/api/lessons/{lesson.id}/attendance", {"lead_id": lead["id"], "status": "present"}
    # owner 23.12.2026: the trial visitor who came is saved only with the level and its description
    r = await client.put(url, headers=th, json={"topic": "Тема", "marks": [mark]})
    assert r.status_code == 400 and "выберите уровень" in r.text
    r = await client.put(url, headers=th, json={"topic": "Тема", "marks": [mark | {"trial_level_id": lv, "trial_note": "коротко"}]})
    assert r.status_code == 400 and "подробнее" in r.text
    r = await client.put(url, headers=th, json={"topic": "Тема", "marks": [mark | {"trial_level_id": lv, "trial_note": "Читает хорошо, говорит слабо, времена путает."}]})
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["rows"] if x["lead_id"] == lead["id"])
    assert row["trial_level_id"] == lv and row["trial_note"].startswith("Читает хорошо")
    assert (await client.put(url, headers=th, json={"topic": "Тема", "marks": [mark]})).status_code == 200  # marking again: no second verdict
    tasks = list(await db.scalars(select(Task).where(Task.auto_kind == "trial_level")))
    assert len(tasks) == 1
    tid = tasks[0].id
    t = (await client.get(f"/api/tasks/{tid}", headers=ah)).json()
    assert t["kind"] == "trial" and t["trial"]["stage"] == "admin" and t["trial"]["level_id"] == lv and t["title"].startswith("Определить группу")
    assert [x["id"] for x in t["assignees"]] == [admin.id]
    assert (await client.post(f"/api/tasks/{tid}/trial-level", headers=th, json={"text": "ещё раз отправляю итог"})).status_code in (400, 404)
    r = await client.patch(f"/api/tasks/{tid}", headers=ah, json={"status": "done", "result": "Записать в группу EL-9"})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    notes = [e.text for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead["id"], LeadEvent.meta["trial_level"].as_boolean()))]
    assert any("Читает хорошо" in x for x in notes) and any("EL-9" in x for x in notes)


async def test_crm_strip_and_stage_hint(client, db, owner_h):
    from app.models import LeadStage, Pipeline

    bid = await branch_id(db, YANGI)
    a = await make_staff(db, "sales", [YANGI], "+77081100021", "Менеджер А")
    b = await make_staff(db, "sales", [YANGI], "+77081100022", "Менеджер Б")
    ah, bh = await login(client, a.phone), await login(client, b.phone)
    one = (await client.post("/api/crm/leads", headers=ah, json={"full_name": "Лид А1", "phone": "+77017110021", "branch_id": bid})).json()
    await client.post("/api/crm/leads", headers=ah, json={"full_name": "Лид А2", "phone": "+77017110022", "branch_id": bid})
    await client.post("/api/crm/leads", headers=bh, json={"full_name": "Лид Б1", "phone": "+77017110023", "branch_id": bid})
    r = await client.post(f"/api/crm/leads/{one['id']}/tasks", headers=ah, json={"title": "Позвонить", "due_at": (now() - timedelta(minutes=5)).isoformat()})
    assert r.status_code == 201, r.text
    sa_ = (await client.get("/api/crm/tasks/summary", headers=ah)).json()
    sb = (await client.get("/api/crm/tasks/summary", headers=bh)).json()
    so = (await client.get("/api/crm/tasks/summary", headers=owner_h)).json()
    assert sa_["overdue"] == 1 and sa_["no_task"] == 1 and sa_["new_today"] == 2 and sa_["new_yesterday"] == 0
    assert sb["overdue"] == 0 and sb["no_task"] == 1 and sb["new_today"] == 1
    assert sa_["wide"] is False and so["wide"] is True and so["overdue"] == 1 and so["no_task"] == 2 and so["new_today"] == 3
    # the text under the column's name is kept with the stage and shown on the board
    st = await db.scalar(select(LeadStage).join(Pipeline, Pipeline.id == LeadStage.pipeline_id).where(Pipeline.code == "main", LeadStage.code == "new"))
    body = {"name": st.name, "color": st.color, "stale_after_hours": st.stale_after_hours, "work_hours": st.work_hours}
    r = await client.patch(f"/api/crm/stages/{st.id}", headers=owner_h, json=body | {"hint": "Позвони в течение 10 минут"})
    assert r.status_code == 200 and r.json()["hint"] == "Позвони в течение 10 минут", r.text
    assert (await client.patch(f"/api/crm/stages/{st.id}", headers=owner_h, json=body)).json()["hint"] == "Позвони в течение 10 минут"
    board = (await client.get("/api/crm/board?pipeline=main", headers=ah)).json()
    assert next(c for c in board["columns"] if c["stage"]["code"] == "new")["stage"]["hint"] == "Позвони в течение 10 минут"


async def test_refusal_reason_from_the_list_and_no_lead_without_a_manager(client, db, owner_h):
    from app.models import LeadStage
    from app.modules.crm.service import create_lead

    bid = await branch_id(db, YANGI)
    a = await make_staff(db, "sales", [YANGI], "+77081100031", "Очередь А")
    b = await make_staff(db, "sales", [YANGI], "+77081100032", "Очередь Б")
    got = []
    for i in range(4):  # leads from Instagram come with nobody: managers take them in turn
        lead = await create_lead(db, full_name=f"Инста {i}", phone=None, branch_id=bid if i % 2 else None, source="instagram", owner_id=None, notify=False)
        got.append(lead.assignee_id)
    assert all(got) and {a.id, b.id} <= set(got)
    await db.commit()
    lid = (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Отказник", "phone": "+77017110031", "branch_id": bid})).json()["id"]
    r = await client.patch(f"/api/crm/leads/{lid}", headers=owner_h, json={"assignee_id": None})
    assert r.status_code == 400
    assert (await client.patch(f"/api/crm/leads/{lid}", headers=owner_h, json={"assignee_id": a.id})).json()["assignee_id"] == a.id
    lost = await db.scalar(select(LeadStage).where(LeadStage.is_lost.is_(True)).order_by(LeadStage.id))
    url = f"/api/crm/leads/{lid}/stage"
    assert (await client.post(url, headers=owner_h, json={"stage_id": lost.id})).status_code == 400
    assert (await client.post(url, headers=owner_h, json={"stage_id": lost.id, "lost_kind": "other", "lost_reason": "так"})).status_code == 400
    r = await client.post(url, headers=owner_h, json={"stage_id": lost.id, "lost_kind": "competitor"})  # the comment is optional
    assert r.status_code == 200 and r.json()["lost_kind"] == "competitor" and r.json()["lost_reason"] is None
    # the leads left without a manager are handed out by the job
    row = await db.get(Lead, (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Ничей", "phone": "+77017110032", "branch_id": bid})).json()["id"])
    row.assignee_id = None
    await db.flush()
    pre = await jobs.assign_leads(db, False)
    assert pre["leads"] >= 1 and row.assignee_id is None
    await jobs.assign_leads(db, True)
    await db.refresh(row)
    assert row.assignee_id in (a.id, b.id)
    assert (await jobs.assign_leads(db, False))["leads"] == 0


async def test_trial_reminder_three_hours_before(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77081100041", "Напоминалка")
    teacher = await make_staff(db, "teacher", [YANGI], "+77081100042", "Учитель Н")
    sh = await login(client, sales.phone)
    lv = await level_id(db, "ELE")
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "EL-R", "branch_id": bid, "level_id": lv, "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    ids = []
    for i, hours in enumerate((6, 2)):
        lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": f"Напомнить {i}", "phone": f"+7701711004{i}", "branch_id": bid, "age": 20})).json()
        lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=lv, teacher_id=teacher.id, room_id=room.id,
                        starts_at=now() + timedelta(hours=hours, days=i), ends_at=now() + timedelta(hours=hours + 1, days=i))
        db.add(lesson)
        await db.flush()
        assert (await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lesson.id})).status_code == 200
        ids.append((lead["id"], lesson))
    assert await jobs.trial_reminders(db, now()) == 0  # one is 6 hours away, the other a day away
    ids[0][1].starts_at, ids[0][1].ends_at = now() + timedelta(hours=2, minutes=50), now() + timedelta(hours=3, minutes=30)
    await db.flush()
    ids[1][1].starts_at, ids[1][1].ends_at = now() + timedelta(hours=2), now() + timedelta(hours=2, minutes=40)
    row = await db.get(Lead, ids[1][0])
    await db.flush()
    await db.refresh(row)
    # the first was booked long before, the second less than three hours before its lesson
    for lid, _ in ids[:1]:
        for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lid, LeadEvent.kind == "trial")):
            e.at = now() - timedelta(hours=5)
        (await db.get(Lead, lid)).stage_changed_at = now() - timedelta(hours=5)
    await db.flush()
    assert await jobs.trial_reminders(db, now()) == 1
    ev = await db.scalar(select(LeadEvent).where(LeadEvent.lead_id == ids[0][0], LeadEvent.meta["remind"].as_boolean()))
    assert ev is not None and "sent" not in ev.meta  # owner 15.12: nothing goes to the client in WhatsApp
    assert await jobs.trial_reminders(db, now()) == 0
