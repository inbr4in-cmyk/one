"""Owner, 04.12.2026: the teacher's pay is hidden until the month is settled, a teacher sees only the parents' number
of a student, every student must be marked, the day a student stopped coming, the report by follow-up tasks."""
from datetime import timedelta

from app.services.clock import period_of, today
from tests.conftest import login, make_staff
from tests.test_core_learning import YANGI, _lesson_now, _setup, _student


async def _group_of(db, client, owner_h, n, tag):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    ids = []
    for k in range(n):
        s = await _student(db, client, owner_h, bid, f"{tag} {k}", f"+770540{tag[:1].encode().hex()[:2]}{k}00")
        r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
        assert r.status_code in (200, 201), r.text
        ids.append(s["id"])
    return bid, teacher, room, g, ids


async def test_teacher_sees_his_pay_only_after_the_month_is_settled(client, db, owner_h):
    bid, teacher, room, g, ids = await _group_of(db, client, owner_h, 2, "Расчёт")
    period = period_of(today())
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h,
                         json={"topic": "Тема урока", "marks": [{"student_id": i, "status": "present"} for i in ids]})
    assert r.status_code == 200, r.text
    r = await client.post("/api/payroll/adjust", headers=owner_h, json={
        "user_id": teacher.id, "branch_id": bid, "kind": "bonus", "amount": 1000, "description": "Премия"})
    assert r.status_code == 201, r.text
    th = await login(client, teacher.phone)
    my = (await client.get("/api/payroll/my", headers=th)).json()
    assert my["veiled"] is True and my["total"] == 0
    person = (await client.get(f"/api/payroll/person?user_id={teacher.id}&period={period}", headers=th)).json()
    assert person["veiled"] is True and not person.get("other") and not person.get("lessons")
    assert (await client.get(f"/api/payroll/accruals?user_id={teacher.id}&period={period}", headers=th)).json() == []
    bd = (await client.get(f"/api/payroll/breakdown?user_id={teacher.id}", headers=th)).json()
    assert bd["veiled"] is True and bd["total"] == 0
    # the admin sees everything as before
    assert (await client.get(f"/api/payroll/breakdown?user_id={teacher.id}", headers=owner_h)).json()["total"] == 3500

    r = await client.post("/api/payroll/payouts", headers=owner_h, json={
        "user_id": teacher.id, "branch_id": bid, "period": period, "lines": [{"part": "rate", "amount": 2500}]})
    assert r.status_code == 201, r.text
    my = (await client.get("/api/payroll/my", headers=th)).json()
    assert not my.get("veiled") and my["total"] == 3500
    bd = (await client.get(f"/api/payroll/breakdown?user_id={teacher.id}", headers=th)).json()
    assert not bd.get("veiled") and bd["total"] == 3500


async def test_teacher_sees_only_the_parents_number_of_a_student(client, db, owner_h):
    bid, teacher, room, g, ids = await _group_of(db, client, owner_h, 1, "Карта")
    sid = ids[0]
    await client.post("/api/payments", headers=owner_h, json={"student_id": sid, "lessons": 12, "method": "kaspi"})
    full = (await client.get(f"/api/students/{sid}", headers=owner_h)).json()
    assert full["balance"]["lessons_left"] == 12 and not full.get("limited")
    th = await login(client, teacher.phone)
    r = await client.get(f"/api/students/{sid}", headers=th)
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["limited"] is True and card["phone"] is None and card["birth_date"] is None and card["notes"] is None
    assert card["balance"]["lessons_left"] == 0 and card["lessons_left"] == 0 and card["money_balance"] == 0
    assert [x["phone"] for x in card["guardians"]] == [x["phone"] for x in full["guardians"]]
    assert card["guardians"][0]["phone"].startswith("+7") and "*" not in card["guardians"][0]["phone"]
    assert (await client.get(f"/api/students/{sid}/ledger", headers=th)).status_code == 403
    assert (await client.get(f"/api/students/{sid}/history", headers=th)).status_code == 403
    # the balance is closed for him in the group's list and on the attendance sheet too
    assert [m["lessons_left"] for m in (await client.get(f"/api/groups/{g['id']}/members", headers=th)).json()] == [None]
    assert [m["lessons_left"] for m in (await client.get(f"/api/groups/{g['id']}/members", headers=owner_h)).json()] == [12]
    lesson = await _lesson_now(db, g, teacher, room)
    assert [x["lessons_left"] for x in (await client.get(f"/api/lessons/{lesson.id}/attendance", headers=th)).json()["rows"]] == [None]
    assert [x["lessons_left"] for x in (await client.get(f"/api/lessons/{lesson.id}/attendance", headers=owner_h)).json()["rows"]] == [12]
    rows = (await client.get("/api/students", headers=th)).json()
    rows = rows["items"] if isinstance(rows, dict) else rows
    mine = next(x for x in rows if x["id"] == sid)
    assert mine["limited"] is True and mine["lessons_left"] == 0 and mine["phone"] is None


async def test_every_student_must_be_marked(client, db, owner_h):
    bid, teacher, room, g, ids = await _group_of(db, client, owner_h, 3, "Отметка")
    lesson = await _lesson_now(db, g, teacher, room)
    th = await login(client, teacher.phone)
    part = [{"student_id": ids[0], "status": "present"}, {"student_id": ids[1], "status": "absent"}]
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th, json={"topic": "Тема урока", "marks": part})
    assert r.status_code == 400 and "без отметки 1" in r.json()["detail"] and "Отметка 2" in r.json()["detail"]
    sheet = (await client.get(f"/api/lessons/{lesson.id}/attendance", headers=th)).json()
    assert all(not x.get("status") for x in sheet["rows"])  # nothing was saved
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th,
                         json={"topic": "Тема урока", "marks": [*part, {"student_id": ids[2], "status": "excused"}]})
    assert r.status_code == 200, r.text


async def test_leave_date_in_the_past_and_the_report_by_tasks(client, db, owner_h):
    bid, teacher, room, g, ids = await _group_of(db, client, owner_h, 2, "Уход")
    th = await login(client, teacher.phone)
    office = await make_staff(db, "office_manager", [YANGI], "+77030000441", "Офис Менеджер")
    oh = await login(client, office.phone)
    since = today() - timedelta(days=6)
    r = await client.patch(f"/api/students/{ids[0]}", headers=oh, json={
        "status": "left", "leave_reason": "переезд", "left_on": (today() + timedelta(days=1)).isoformat()})
    assert r.status_code == 400, r.text
    r = await client.patch(f"/api/students/{ids[0]}", headers=oh, json={
        "status": "left", "leave_reason": "переезд", "left_on": since.isoformat()})
    assert r.status_code == 200, r.text
    card = (await client.get(f"/api/students/{ids[0]}", headers=owner_h)).json()
    assert card["status"] != "left" and card["leave_request"]["left_on"] == since.isoformat()

    rep = (await client.get("/api/reports/tasks", headers=owner_h)).json()
    row = next(x for x in rep["leave"]["rows"] if x["student_id"] == ids[0])
    assert row["state"] == "open" and rep["leave"]["count"] >= 1
    # the admin decides: left on the day the teacher named
    r = await client.post(f"/api/students/{ids[0]}/leave-decision", headers=owner_h, json={
        "left": True, "reason": "переезд", "left_on": since.isoformat()})
    assert r.status_code == 200, r.text
    rep = (await client.get("/api/reports/tasks", headers=owner_h)).json()
    row = next(x for x in rep["leave"]["rows"] if x["student_id"] == ids[0])
    assert row["state"] == "left" and row["left_on"] == since.isoformat() and "переезд" in (row["reason"] or "")
    # the admin marks «ушёл» directly: also in the report, with who did it
    r = await client.patch(f"/api/students/{ids[1]}", headers=owner_h, json={
        "status": "left", "leave_reason": "дорого", "left_on": (today() - timedelta(days=2)).isoformat()})
    assert r.status_code == 200 and r.json()["status"] == "left", r.text
    rep = (await client.get("/api/reports/tasks", headers=owner_h)).json()
    row = next(x for x in rep["leave"]["rows"] if x["student_id"] == ids[1])
    assert row["state"] == "left" and row["left_on"] == (today() - timedelta(days=2)).isoformat() and row["responsible"]
    # owner, 12.12.2026: the status now and since when; the first student's row carries the day of his task
    assert row["status"] == "left" and row["status_since"] == (today() - timedelta(days=2)).isoformat()
    first = next(x for x in rep["leave"]["rows"] if x["student_id"] == ids[0])
    assert first["status"] == "left" and first["status_since"] == since.isoformat() and first["task_on"] == today().isoformat()
    x = await client.get("/api/reports/tasks.xlsx?kind=leave", headers=owner_h)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert (await client.get("/api/reports/tasks", headers=th)).status_code == 403
    x = await client.get("/api/reports/tasks.xlsx?kind=absence", headers=owner_h)
    assert x.status_code == 200 and x.content[:2] == b"PK"
