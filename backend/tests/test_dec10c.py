"""Owner, 10.12.2026: a support lesson is made only through a task (teacher asks → branch admin sets → teacher reports)."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Accrual, Lesson, Role, UserRole
from app.services.clock import now
from tests.conftest import login, make_staff
from tests.test_core_learning import _setup, _student


async def test_support_lesson_goes_through_a_task(client, db, owner_h, monkeypatch):
    from app.modules.academics import router as academics

    monkeypatch.setattr(academics, "SUPPORT_BY_TASK_ONLY", True)
    bid, teacher, room, g = await _setup(db, client, owner_h)
    ids = [(await _student(db, client, owner_h, bid, f"Отстающий {i}", f"+7705111550{i}"))["id"] for i in range(2)]
    for i in ids:
        r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": i})
        assert r.status_code in (200, 201), r.text
    admin = await make_staff(db, "branch_admin", ["Янги шахар"], "+77015550401", "Админ филиала")
    other = await make_staff(db, "teacher", ["Янги шахар"], "+77015550402", "Другой учитель")
    meth = await make_staff(db, "teacher", ["Янги шахар"], "+77015550403", "Методист школы")
    role = Role(code="role_meth", name="Методист", is_system=False)
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=meth.id, role_id=role.id))
    await db.flush()
    th, ah, oh, mh = [await login(client, u.phone) for u in (teacher, admin, other, meth)]
    s = (now() + timedelta(hours=2)).replace(microsecond=0)
    slot = {"teacher_id": teacher.id, "room_id": room.id, "starts_at": s.isoformat(), "ends_at": (s + timedelta(minutes=60)).isoformat()}
    # the timetable no longer makes a support lesson
    r = await client.post("/api/lessons", headers=owner_h, json=slot | {"support": True, "student_ids": ids})
    assert r.status_code == 400 and "через задачу" in r.text
    # the teacher asks
    assert (await client.post("/api/tasks/support", headers=th, json={"student_ids": ids, "reason": "ок"})).status_code in (400, 422)
    r = await client.post("/api/tasks/support", headers=th, json={"student_ids": ids, "reason": "Пропустили Past Simple, отстают"})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["kind"] == "support" and t["support"]["stage"] == "request" and len(t["support"]["students"]) == 2
    assert admin.id in [a["id"] for a in t["assignees"]]
    assert (await client.post("/api/tasks/support", headers=oh, json={"student_ids": ids, "reason": "Чужие ученики"})).status_code == 404
    # only the admin sets the lesson; the methodist sees the task
    assert (await client.post(f"/api/tasks/{t['id']}/support/schedule", headers=th, json=slot)).status_code == 403
    assert (await client.get(f"/api/tasks/{t['id']}", headers=mh)).status_code == 200
    assert (await client.get(f"/api/tasks/{t['id']}", headers=oh)).status_code == 404
    assert (await client.patch(f"/api/tasks/{t['id']}", headers=ah, json={"status": "done", "result": "готово"})).status_code == 400
    r = await client.post(f"/api/tasks/{t['id']}/support/schedule", headers=ah, json=slot | {"ends_at": (s + timedelta(minutes=10)).isoformat()})
    assert r.status_code == 400
    r = await client.post(f"/api/tasks/{t['id']}/support/schedule", headers=ah, json=slot)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["status"] == "in_progress" and t["support"]["stage"] == "scheduled" and t["support"]["lesson"]["minutes"] == 60
    assert [a["id"] for a in t["assignees"]] == [teacher.id] and t["link_type"] == "lesson"
    lesson = await db.get(Lesson, t["link_id"])
    assert lesson.is_support and lesson.teacher_id == teacher.id
    assert (await client.post(f"/api/tasks/{t['id']}/support/schedule", headers=ah, json=slot)).status_code == 409  # the same time is taken
    # Owner, 11.12.2026: the admin may set several lessons for one request
    s2 = s + timedelta(days=1)
    r = await client.post(f"/api/tasks/{t['id']}/support/schedule", headers=ah,
                          json=slot | {"starts_at": s2.isoformat(), "ends_at": (s2 + timedelta(minutes=60)).isoformat()})
    assert r.status_code == 200 and len(r.json()["support"]["lessons"]) == 2, r.text
    second = next(x["id"] for x in r.json()["support"]["lessons"] if x["id"] != t["link_id"])
    # the report closes the task, after the lesson is marked
    body = {"topic": "Past Simple", "text": "Разобрали правило, сделали 20 упражнений"}
    r = await client.post(f"/api/tasks/{t['id']}/support/report", headers=th, json=body)
    assert r.status_code == 400 and "отметьте" in r.text
    lesson.starts_at, lesson.ends_at = now() - timedelta(minutes=65), now() - timedelta(minutes=5)
    await db.flush()
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th,
                         json={"topic": "Past Simple", "marks": [{"student_id": ids[0], "status": "present"}, {"student_id": ids[1], "status": "absent"}]})
    assert r.status_code == 200, r.text
    assert (await client.post(f"/api/tasks/{t['id']}/support/report", headers=oh, json=body)).status_code == 404
    r = await client.post(f"/api/tasks/{t['id']}/support/report", headers=th, json=body)
    assert r.status_code == 200, r.text
    # one of two lessons is reported: the task stays open until the second one
    assert r.json()["status"] == "in_progress" and [x["reported"] for x in r.json()["support"]["lessons"]] == [True, False]
    l2 = await db.get(Lesson, second)
    l2.starts_at, l2.ends_at = now() - timedelta(minutes=185), now() - timedelta(minutes=125)
    await db.flush()
    r = await client.put(f"/api/lessons/{second}/attendance", headers=th,
                         json={"topic": "Past Simple 2", "marks": [{"student_id": ids[0], "status": "present"}, {"student_id": ids[1], "status": "present"}]})
    assert r.status_code == 200, r.text
    assert (await client.post(f"/api/tasks/{t['id']}/support/report", headers=th, json=body | {"lesson_id": lesson.id})).status_code == 400
    r = await client.post(f"/api/tasks/{t['id']}/support/report", headers=th, json=body | {"lesson_id": second})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done" and r.json()["support"]["stage"] == "done"
    notes = (await client.get(f"/api/tasks/{t['id']}/comments", headers=mh)).json()
    assert any("Past Simple" in c["text"] and "20 упражнений" in c["text"] for c in notes)
    acc = await db.scalar(select(Accrual).where(Accrual.ref_type == "lesson", Accrual.ref_id == lesson.id))
    assert acc.amount == 2000  # paid by its length, as before
    # the methodist's list of support tasks
    seen = (await client.get("/api/tasks?box=all&kind=support&status=done", headers=mh)).json()
    assert [x["id"] for x in seen["items"]] == [t["id"]]


async def test_a_declined_request_goes_back_to_the_teacher(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    sid = (await _student(db, client, owner_h, bid, "Ученик Один", "+77051115510"))["id"]
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": sid})
    th = await login(client, teacher.phone)
    t = (await client.post("/api/tasks/support", headers=th, json={"student_ids": [sid], "reason": "Хочет остаться после урока"})).json()
    assert (await client.post(f"/api/tasks/{t['id']}/support/decline", headers=th, json={"reason": "нет"})).status_code == 403
    r = await client.post(f"/api/tasks/{t['id']}/support/decline", headers=owner_h, json={"reason": "Ученик уже догнал группу"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["support"]["stage"] == "declined"
    assert not list(await db.scalars(select(Lesson).where(Lesson.is_support.is_(True))))
