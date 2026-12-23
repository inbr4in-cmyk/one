"""«Старый лид» (owner, 08.12.2026): the column after «Отказ» where the programme asks for nothing."""
from datetime import timedelta

from sqlalchemy import select

from app import jobs
from app.models import Lead, LeadStage, Notification, Setting
from app.services.clock import now
from app.services.crm import stage_by_code
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def test_old_lead_column_is_last_and_asks_for_nothing(client, db, owner_h):
    a = await make_staff(db, "sales", [YANGI], "+77052228001", "Менеджер А")
    await db.commit()
    ah = await login(client, a.phone)
    old, lost = await stage_by_code(db, "main", "old"), await stage_by_code(db, "main", "lost")
    contacted = await stage_by_code(db, "main", "contacted")
    contacted.work_hours = 2
    await db.flush()

    # the column stands after «Отказ», a new column goes before the final ones, the order keeps it last
    main = next(p for p in (await client.get("/api/crm/pipelines", headers=owner_h)).json() if p["code"] == "main")
    assert [s["code"] for s in main["stages"]][-2:] == ["lost", "old"] and main["stages"][-1]["system"] is True
    r = await client.post(f"/api/crm/pipelines/{main['id']}/stages", headers=owner_h, json={"name": "Думает"})
    assert r.status_code == 201, r.text
    ids = [s["id"] for s in main["stages"]] + [r.json()["id"]]
    codes = [s["code"] for s in (await client.put(f"/api/crm/pipelines/{main['id']}/order", headers=owner_h,
                                                  json={"stage_ids": list(reversed(ids))})).json()]
    assert codes[-1] == "old" and set(codes[-3:-1]) == {"paid", "lost"}
    r = await client.patch(f"/api/crm/stages/{old.id}", headers=owner_h, json={"name": "Старый лид", "stale_after_hours": 5, "work_hours": 3})
    assert r.status_code == 200 and r.json()["stale_after_hours"] is None and r.json()["work_hours"] is None
    assert (await client.post(f"/api/crm/stages/{old.id}/archive", headers=owner_h)).status_code == 400

    bid = await branch_id(db, YANGI)
    lead = (await client.post("/api/crm/leads", headers=ah, json={"full_name": "Давний Клиент", "phone": "+77052228002", "branch_id": bid})).json()
    lid = lead["id"]
    r = await client.post(f"/api/crm/leads/{lid}/stage", headers=ah, json={"stage_id": lost.id, "lost_kind": "far", "lost_reason": "Далеко ездить"})
    assert r.status_code == 200, r.text
    # from «Отказ» to «Старый лид»: no reason is asked again, the old one stays
    r = await client.post(f"/api/crm/leads/{lid}/stage", headers=ah, json={"stage_id": old.id})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["needs_task"] is False and card["stale"] is False and card["unanswered"] is False and card["free"] is False
    assert card["lost_kind"] == "far" and card["work_due_at"] is None

    # nothing reminds about it, however long it lies there
    row = await db.get(Lead, lid)
    await db.refresh(row)
    row.created_at = row.stage_changed_at = row.last_activity_at = now() - timedelta(days=40)
    s = await db.scalar(select(Setting).where(Setting.key == "lead_idle_hours"))
    if s is None:
        db.add(Setting(key="lead_idle_hours", value={"v": 1}))
    else:
        s.value = {"v": 1}
    await db.flush()
    before = len(list(await db.scalars(select(Notification.id).where(Notification.user_id == a.id))))
    out = await jobs.lead_control(db)
    assert out["freed"] == 0 and await jobs.stale_leads(db) == 0
    assert len(list(await db.scalars(select(Notification.id).where(Notification.user_id == a.id)))) == before
    board = (await client.get("/api/crm/board", headers=ah)).json()
    col = next(c for c in board["columns"] if c["stage"]["code"] == "old")
    assert col["total"] == 1 and col["leads"][0]["id"] == lid  # the whole column, not only the last 30 days
    todo = (await client.get("/api/crm/tasks", headers=ah)).json()
    assert lid not in [x["id"] for x in todo.get("bare", [])]

    # everything works there: a note, a task; closing the task does not ask for the next one
    assert (await client.post(f"/api/crm/leads/{lid}/events", headers=ah, json={"kind": "note", "text": "Позвонил, подумают"})).status_code == 201
    t = await client.post(f"/api/crm/leads/{lid}/tasks", headers=ah, json={"title": "Перезвонить", "due_at": (now() + timedelta(days=1)).isoformat()})
    assert t.status_code == 201, t.text
    assert (await client.post(f"/api/crm/tasks/{t.json()['id']}/done", headers=ah, json={})).status_code == 200

    # taken back into work: an ordinary lead again, with the stage's clock
    r = await client.post(f"/api/crm/leads/{lid}/stage", headers=ah, json={"stage_id": contacted.id})
    assert r.status_code == 200, r.text
    assert r.json()["needs_task"] is True and r.json()["work_due_at"] is not None and r.json()["lost_kind"] is None


async def test_trial_bonus_goes_to_the_teacher_of_the_last_trial_the_client_came_to(client, db, owner_h):
    """Two trial lessons with different teachers, a third booked and missed, then the student joins another
    teacher's group and pays: 500 goes to the teacher of the second trial."""
    from app.models import Accrual, Lesson, Room
    from tests.conftest import level_id

    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77052228011", "Продажник")
    office = await make_staff(db, "office_manager", [YANGI], "+77052228012", "Офис")
    t1 = await make_staff(db, "teacher", [YANGI], "+77052228013", "Жамила")
    t2 = await make_staff(db, "teacher", [YANGI], "+77052228014", "Вторая")
    t3 = await make_staff(db, "teacher", [YANGI], "+77052228015", "Третья")
    await db.commit()
    sh, oh = await login(client, sales.phone), await login(client, office.phone)
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Два Пробных", "phone": "+77052228016", "branch_id": bid})).json()
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == bid)))
    groups = []
    for i, t in enumerate((t1, t2, t3)):
        g = (await client.post("/api/groups", headers=owner_h, json={"name": f"TB-{i}", "branch_id": bid,
                                                                     "level_id": await level_id(db, "ELE"), "teacher_id": t.id})).json()
        groups.append(g)
        lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=t.id, room_id=rooms[0].id,
                        starts_at=now() + timedelta(hours=1 + 3 * i), ends_at=now() + timedelta(hours=2 + 3 * i))
        db.add(lesson)
        await db.flush()
        r = await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lesson.id, "notify": False})
        assert r.status_code == 200, r.text
        if i < 2:  # came to the first two, the third was only booked
            lesson.starts_at, lesson.ends_at = now() - timedelta(minutes=50 - 20 * i), now() - timedelta(minutes=40 - 20 * i)
            await db.flush()
            r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=await login(client, t.phone),
                                 json={"topic": "Пробный", "marks": [{"lead_id": lead["id"], "status": "present", "trial_level_id": await level_id(db, "ELE"), "trial_note": "Читает, говорит слабо: Elementary"}]})
            assert r.status_code == 200, r.text
    paid = await stage_by_code(db, "main", "paid")
    assert (await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": paid.id})).status_code == 200
    sid = (await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=oh, json={})).json()["student_id"]
    await client.post(f"/api/groups/{groups[2]['id']}/members", headers=oh, json={"student_id": sid})
    r = await client.post("/api/payments", headers=oh, json={"student_id": sid, "lessons": 8, "method": "kaspi"})
    assert r.status_code == 201, r.text
    got = [(a.user_id, a.amount) for a in await db.scalars(select(Accrual).where(Accrual.kind == "trial_retention"))]
    assert got == [(t2.id, 500)]


async def test_individual_group_closes_itself_when_its_student_leaves_and_opens_again_if_he_stays(client, db, owner_h):
    from app.models import Group, GroupMember, Lesson, Room, ScheduleRule
    from app.services.clock import today
    from tests.conftest import level_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, YANGI)
    teacher = await make_staff(db, "teacher", [YANGI], "+77052228021", "Учитель Индив")
    await db.commit()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))

    async def private(name, kind, phones):
        g = (await client.post("/api/groups", headers=owner_h, json={"name": name, "branch_id": bid, "kind": kind,
                                                                     "level_id": await level_id(db, "ELE"), "teacher_id": teacher.id})).json()
        ids = []
        for i, ph in enumerate(phones):
            s = await _student(db, client, owner_h, bid, f"{name} {i}", ph)
            r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
            assert r.status_code in (200, 201), r.text
            ids.append(s["id"])
        return g, ids

    g, (sid,) = await private("indiv-Тест", "individual", ["+77052228022"])
    held = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                  starts_at=now() - timedelta(days=2), ends_at=now() - timedelta(days=2) + timedelta(hours=1), status="done")
    ahead = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                   starts_at=now() + timedelta(days=2), ends_at=now() + timedelta(days=2, hours=1))
    db.add_all([held, ahead])
    await db.commit()
    r = await client.post(f"/api/students/{sid}/leave-decision", headers=owner_h, json={"left": True, "reason": "Уехал"})
    assert r.status_code == 200, r.text
    row = await db.get(Group, g["id"])
    await db.refresh(row)
    await db.refresh(ahead)
    await db.refresh(held)
    assert row.archived_at is not None and row.status == "finished"
    assert ahead.status == "cancelled" and held.status == "done"  # what was held stays
    assert g["id"] not in [x["id"] for x in (await client.get("/api/groups", headers=owner_h)).json()]
    # he stays after all: the group and its lesson are back
    r = await client.post(f"/api/students/{sid}/leave-decision", headers=owner_h, json={"left": False, "reason": "Передумал"})
    assert r.status_code == 200, r.text
    await db.refresh(row)
    await db.refresh(ahead)
    assert row.archived_at is None and row.status == "active" and ahead.status == "planned"
    assert await db.scalar(select(GroupMember.id).where(GroupMember.group_id == row.id, GroupMember.left_on.is_(None)))

    # «Закончил» closes it as well
    r = await client.patch(f"/api/students/{sid}", headers=owner_h, json={"status": "finished"})
    assert r.status_code == 200, r.text
    await db.refresh(row)
    assert row.archived_at is not None

    # a duo closes only when both are gone
    d, (a, b) = await private("duo-Тест", "duo", ["+77052228023", "+77052228024"])
    assert (await client.delete(f"/api/groups/{d['id']}/members/{a}", headers=owner_h)).status_code == 204
    duo = await db.get(Group, d["id"])
    await db.refresh(duo)
    assert duo.archived_at is None
    assert (await client.delete(f"/api/groups/{d['id']}/members/{b}", headers=owner_h)).status_code == 204
    await db.refresh(duo)
    assert duo.archived_at is not None
