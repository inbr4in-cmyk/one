"""Owner, 22.12.2026: a teacher cancels or moves a lesson only through the branch admin (reason → task → approval), the
methodist sees it; a lesson nobody came to needs no description."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Lesson, Notification, Task
from app.services.clock import now
from tests.conftest import login, make_staff
from tests.test_core_learning import YANGI
from tests.test_core_learning import _lesson_now, _setup, _student


async def _future(db, g, teacher, room, days=2):
    lesson = Lesson(branch_id=g["branch_id"], group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(days=days), ends_at=now() + timedelta(days=days, hours=1))
    db.add(lesson)
    await db.flush()
    await db.commit()
    return lesson


async def test_teacher_cancel_and_move_need_admin(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    admin = await make_staff(db, "branch_admin", [YANGI], "+77020000091", "Админ Филиала")
    th, ah = await login(client, teacher.phone), await login(client, admin.phone)
    lesson = await _future(db, g, teacher, room)
    assert (await client.post(f"/api/lessons/{lesson.id}/cancel", headers=th, json={"reason": "Болею"})).status_code == 403
    r = await client.post(f"/api/lessons/{lesson.id}/change-request", headers=th, json={"action": "cancel", "reason": ""})
    assert r.status_code == 422
    assert (await client.get(f"/api/lessons/{lesson.id}/change-request", headers=th)).json()["can_ask"] is True
    # owner 23.12.2026: only individual, duo and trio: a group of 4 is not asked by the teacher
    from app.models import GroupMember

    for i in range(4):
        sid = (await _student(db, client, owner_h, g["branch_id"], f"Ученик {i}", f"+7705111440{i}"))["id"]
        db.add(GroupMember(group_id=g["id"], student_id=sid, joined_on=lesson.starts_at.date()))
    await db.commit()
    r = await client.post(f"/api/lessons/{lesson.id}/change-request", headers=th, json={"action": "cancel", "reason": "Болею"})
    assert r.status_code == 400 and "трио" in r.text
    assert (await client.get(f"/api/lessons/{lesson.id}/change-request", headers=th)).json()["can_ask"] is False
    from sqlalchemy import delete as _del
    await db.execute(_del(GroupMember).where(GroupMember.group_id == g["id"]))
    await db.commit()
    r = await client.post(f"/api/lessons/{lesson.id}/change-request", headers=th, json={"action": "cancel", "reason": "Болею"})
    assert r.status_code == 201, r.text
    tid = r.json()["request"]["id"]
    assert r.json()["request"]["kind"] == "lesson" and r.json()["request"]["lesson_change"]["reason"] == "Болею"
    assert (await client.post(f"/api/lessons/{lesson.id}/change-request", headers=th, json={"action": "cancel", "reason": "Ещё"})).status_code == 409
    await db.refresh(lesson)
    assert lesson.status == "planned"  # nothing changes before the admin says yes
    assert await db.scalar(select(Notification.id).where(Notification.user_id == admin.id, Notification.link == f"/tasks/{tid}"))
    # the teacher can't approve his own request, nor close it by status
    assert (await client.post(f"/api/tasks/{tid}/lesson-change-result", headers=th, json={"approve": True})).status_code == 400
    assert (await client.patch(f"/api/tasks/{tid}", headers=ah, json={"status": "done", "result": "ok"})).status_code == 400
    assert (await client.post(f"/api/tasks/{tid}/lesson-change-result", headers=ah, json={"approve": False})).status_code == 400
    r = await client.post(f"/api/tasks/{tid}/lesson-change-result", headers=ah, json={"approve": True})
    assert r.status_code == 200, r.text
    await db.refresh(lesson)
    assert lesson.status == "cancelled" and lesson.cancel_reason == "Болею"
    assert await db.scalar(select(Notification.id).where(Notification.user_id == teacher.id, Notification.link == f"/tasks/{tid}"))

    # a move: declined first, then approved with the admin's own time
    l2 = await _future(db, g, teacher, room, days=3)
    new_at = l2.starts_at + timedelta(days=1)
    body = {"action": "move", "reason": "Семинар", "starts_at": new_at.isoformat(), "ends_at": (new_at + timedelta(hours=1)).isoformat()}
    r = await client.post(f"/api/lessons/{l2.id}/change-request", headers=th, json=body)
    assert r.status_code == 201, r.text
    tid = r.json()["request"]["id"]
    r = await client.post(f"/api/tasks/{tid}/lesson-change-result", headers=ah, json={"approve": False, "text": "Нет замены"})
    assert r.status_code == 200 and r.json()["lesson_change"]["decision"] == "declined"
    await db.refresh(l2)
    assert l2.status == "planned"
    r = await client.post(f"/api/lessons/{l2.id}/change-request", headers=th, json=body)
    tid = r.json()["request"]["id"]
    other = new_at + timedelta(hours=2)
    r = await client.post(f"/api/tasks/{tid}/lesson-change-result", headers=ah, json={
        "approve": True, "starts_at": other.isoformat(), "ends_at": (other + timedelta(hours=1)).isoformat()})
    assert r.status_code == 200, r.text
    new_id = r.json()["lesson_change"]["new_lesson_id"]
    new = await db.get(Lesson, new_id)
    assert new.moved_from_id == l2.id and abs((new.starts_at - other).total_seconds()) < 1
    t = await db.get(Task, tid)
    assert t.status == "done"


async def test_methodist_sees_lesson_requests(db, client, owner_h):
    from app.models import Role, UserRole

    bid, teacher, room, g = await _setup(db, client, owner_h)
    m = await make_staff(db, "office_manager", [YANGI], "+77020000092", "Методист Тест")
    role = Role(code="role_meth_t", name="Методист")
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=m.id, role_id=role.id))
    await db.commit()
    th, mh = await login(client, teacher.phone), await login(client, m.phone)
    lesson = await _future(db, g, teacher, room)
    r = await client.post(f"/api/lessons/{lesson.id}/change-request", headers=th, json={"action": "cancel", "reason": "Болею"})
    tid = r.json()["request"]["id"]
    assert (await client.get(f"/api/tasks/{tid}", headers=mh)).status_code == 200
    assert await db.scalar(select(Notification.id).where(Notification.user_id == m.id, Notification.link == f"/tasks/{tid}"))


async def test_nobody_came_needs_no_description(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Ученик Нет", "+77051113399")
    assert (await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})).status_code == 201
    lesson = await _lesson_now(db, g, teacher, room)
    await db.commit()
    th = await login(client, teacher.phone)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th, json={"marks": [{"student_id": s["id"], "status": "present"}]})
    assert r.status_code == 400
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th, json={"marks": [{"student_id": s["id"], "status": "absent"}]})
    assert r.status_code == 200, r.text


async def test_task_delete_only_owner_and_filters(db, client, owner_h):
    from app.services.messaging import wants

    bid, teacher, room, g = await _setup(db, client, owner_h)
    admin = await make_staff(db, "branch_admin", [YANGI], "+77020000093", "Админ Два")
    ah = await login(client, admin.phone)
    r = await client.post("/api/tasks", headers=ah, json={"title": "Проверить журнал", "branch_id": bid, "assignee_ids": [teacher.id]})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert (await client.post(f"/api/tasks/{tid}/archive", headers=ah)).status_code == 403
    items = (await client.get(f"/api/tasks?box=all&user_id={teacher.id}", headers=owner_h)).json()["items"]
    assert [x["id"] for x in items] == [tid]
    assert [x["id"] for x in (await client.get("/api/tasks?box=all&role=teacher", headers=owner_h)).json()["items"]] == [tid]
    assert (await client.get("/api/tasks?box=all&role=smm", headers=owner_h)).json()["items"] == []
    assert (await client.post(f"/api/tasks/{tid}/archive", headers=owner_h)).status_code == 204
    smm = await make_staff(db, "smm", [YANGI], "+77020000094", "СММ")
    assert await wants(db, smm.id, "task") and not await wants(db, smm.id, "inbox") and not await wants(db, smm.id, "lead")


async def test_teacher_dashboard(db, client, owner_h):
    from app.models import Attendance

    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Ученик Пропуск", "+77051113388")
    assert (await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})).status_code == 201
    for i in range(3):
        lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                        starts_at=now() - timedelta(hours=2 + i), ends_at=now() - timedelta(hours=1 + i, minutes=30))
        db.add(lesson)
        await db.flush()
        db.add(Attendance(lesson_id=lesson.id, student_id=s["id"], status="absent", marked_by=teacher.id, stars=0))
    await db.commit()
    th = await login(client, teacher.phone)
    r = await client.get("/api/teacher-dashboard", headers=th)
    assert r.status_code == 200, r.text
    d = r.json()
    rows = d["lists"]["absent"]["rows"]
    assert len(rows) == 1 and rows[0]["missed"] == 3 and rows[0]["student"] == "Ученик Пропуск"
    assert {c["key"] for c in d["cards"]} >= {"today", "absent", "feedback"}


async def test_methodist_deletes_held_group_test(db, client, owner_h):
    from app.models import Role, TestSession, UserRole

    bid, teacher, room, g = await _setup(db, client, owner_h)
    from app.models import Test
    t = Test(kind="progress", title="ELE Progress Test 1", level_id=g["level_id"], max_score=10, time_limit_min=40)
    db.add(t)
    await db.flush()
    ts = TestSession(test_id=t.id, group_id=g["id"], branch_id=bid, status="finished", time_limit_min=40)
    db.add(ts)
    m = await make_staff(db, "office_manager", [YANGI], "+77020000095", "Методист Три")
    from app.models.identity import RolePermission

    role = Role(code="role_meth_x", name="Методист")
    role.permissions = [RolePermission(module="tests", action=a, scope="network") for a in ("view", "review")]
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=m.id, role_id=role.id))
    await db.commit()
    th = await login(client, teacher.phone)
    assert (await client.delete(f"/api/test-sessions/{ts.id}", headers=th)).status_code in (403, 404)
    mh = await login(client, m.phone)
    assert (await client.delete(f"/api/test-sessions/{ts.id}", headers=mh)).status_code == 204
    await db.refresh(ts)
    assert ts.archived_at is not None
    assert (await client.get(f"/api/test-sessions/{ts.id}", headers=owner_h)).status_code == 404


async def test_claude_edits_a_fixed_list(db, client, owner_h):
    from tests.test_dec07 import _rpc

    bid, teacher, room, g = await _setup(db, client, owner_h)
    path = (await client.post("/api/ai-access", headers=owner_h, json={"name": "Claude"})).json()["path"]

    async def call(name, args):
        return (await _rpc(client, path, "tools/call", {"name": name, "arguments": args}))["result"]

    r = await call("school_edit", {"method": "POST", "path": "/tasks", "body": {"title": "От Claude", "assignee_ids": [teacher.id]}})
    assert r["isError"] is False, r
    tid = (await client.get("/api/tasks?box=all", headers=owner_h)).json()["items"][0]["id"]
    r = await call("school_edit", {"method": "PATCH", "path": f"/tasks/{tid}", "body": {"description": "Новое описание"}})
    assert r["isError"] is False, r
    r = await call("school_edit", {"method": "POST", "path": f"/tasks/{tid}/archive", "body": {}})
    assert r["isError"] is True  # no deletes
    r = await call("school_edit", {"method": "PATCH", "path": "/students/1", "body": {"full_name": "x"}})
    assert r["isError"] is True
    assert (await call("school_read", {"path": "/bot"}))["isError"] is False
    assert (await call("school_read", {"path": "/settings"}))["isError"] is True
