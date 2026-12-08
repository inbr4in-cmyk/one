"""Owner, 05.12.2026: no attendance without the lesson's description; «Методика» of a group (lessons not by the plan
with the reason); support lessons apart in the student's attendance; old test scores typed in by hand."""
from datetime import timedelta

from app.models import PlanItem
from app.services.clock import today
from tests.conftest import login, make_staff

YANGI = "Янги шахар"
from tests.test_core_learning import _lesson_now, _setup, _student


async def _one(db, client, owner_h, name, phone):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, name, phone)
    r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
    assert r.status_code in (200, 201), r.text
    return bid, teacher, room, g, s["id"]


async def test_attendance_needs_the_description_and_the_group_shows_what_went_not_by_the_plan(client, db, owner_h):
    bid, teacher, room, g, sid = await _one(db, client, owner_h, "План Ученик", "+77054050501")
    th = await login(client, teacher.phone)
    rows = [PlanItem(level_id=g["level_id"], position=i, month=1, title=f"Unit {i}", kind="lesson") for i in (1, 2, 3)]
    db.add_all(rows)
    await db.commit()
    marks = [{"student_id": sid, "status": "present"}]
    l1 = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{l1.id}/attendance", headers=th, json={"marks": marks, "plan_item_id": rows[0].id})
    assert r.status_code == 400 and "описание" in r.json()["detail"], r.text
    r = await client.put(f"/api/lessons/{l1.id}/attendance", headers=th,
                         json={"marks": marks, "plan_item_id": rows[0].id, "topic": "Знакомство, алфавит"})
    assert r.status_code == 200, r.text
    # the next lesson jumps over Unit 2: not by the plan, the description says why
    l1.starts_at, l1.ends_at = l1.starts_at - timedelta(hours=3), l1.ends_at - timedelta(hours=3)
    await db.flush()
    l2 = await _lesson_now(db, g, teacher, room)
    await db.commit()
    r = await client.put(f"/api/lessons/{l2.id}/attendance", headers=th,
                         json={"marks": marks, "plan_item_id": rows[2].id, "topic": "Unit 2 прошли на support-уроке"})
    assert r.status_code == 200, r.text
    m = (await client.get(f"/api/groups/{g['id']}/methodics", headers=th)).json()
    assert m["total"] == 3 and m["done"] == 2 and m["off_plan"] == 1
    by = {x["lesson_id"]: x for x in m["items"]}
    assert by[l1.id]["off_plan"] is False and by[l1.id]["plan_title"] == "Unit 1" and by[l1.id]["note"] == "Знакомство, алфавит"
    assert by[l2.id]["off_plan"] is True and by[l2.id]["expected"] == "Unit 2" and "support" in by[l2.id]["note"]


async def test_support_lessons_are_apart_in_the_students_attendance(client, db, owner_h):
    bid, teacher, room, g, sid = await _one(db, client, owner_h, "Саппорт Ученик", "+77054050502")
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h,
                         json={"topic": "Тема урока", "marks": [{"student_id": sid, "status": "present"}]})
    assert r.status_code == 200, r.text
    lesson.starts_at, lesson.ends_at = lesson.starts_at - timedelta(hours=3), lesson.ends_at - timedelta(hours=3)
    await db.flush()
    sup = await _lesson_now(db, g, teacher, room)
    sup.is_support, sup.topic = True, "Past Simple ещё раз"
    await db.commit()
    r = await client.put(f"/api/lessons/{sup.id}/attendance", headers=owner_h, json={"marks": [{"student_id": sid, "status": "present"}]})
    assert r.status_code == 200, r.text
    month = (await client.get(f"/api/students/{sid}/attendance-month?month={today():%Y-%m}", headers=owner_h)).json()["marks"]
    assert sorted((x["support"], x["topic"]) for x in month) == [(False, None), (True, "Past Simple ещё раз")]


async def test_old_test_scores_typed_in_by_hand(client, db, owner_h):
    bid, teacher, room, g, sid = await _one(db, client, owner_h, "Балл Ученик", "+77054050503")
    th = await login(client, teacher.phone)
    body = {"level_id": g["level_id"], "kind": "progress", "number": 1, "score": 75}
    # a teacher of another group may not; the student's own teacher may (owner, 08.12.2026)
    other = await make_staff(db, "teacher", [YANGI], "+77054050593", "Чужой учитель")
    await db.commit()
    xh = await login(client, other.phone)
    assert (await client.post(f"/api/students/{sid}/old-tests", headers=xh, json=body)).status_code == 403
    assert (await client.get(f"/api/students/{sid}/old-tests/allowed", headers=xh)).json() == {"allowed": False}
    assert (await client.get(f"/api/students/{sid}/old-tests/allowed", headers=th)).json() == {"allowed": True}
    mine = await client.post(f"/api/students/{sid}/old-tests", headers=th, json={**body, "number": 3, "score": 60})
    assert mine.status_code == 201, mine.text
    assert (await client.delete(f"/api/students/{sid}/old-tests/{mine.json()['id']}", headers=th)).status_code == 204
    assert (await client.get(f"/api/students/{sid}/old-tests/allowed", headers=owner_h)).json() == {"allowed": True}
    r = await client.post(f"/api/students/{sid}/old-tests", headers=owner_h, json=body)
    assert r.status_code == 201, r.text
    assert (await client.post(f"/api/students/{sid}/old-tests", headers=owner_h, json=body)).status_code == 400  # twice
    assert (await client.post(f"/api/students/{sid}/old-tests", headers=owner_h, json={**body, "kind": "final", "score": 120})).status_code == 422
    r = await client.post(f"/api/students/{sid}/old-tests", headers=owner_h,
                          json={**body, "kind": "final", "score": 120, "max_score": 150, "taken_on": "2026-06-01"})
    assert r.status_code == 201, r.text
    rows = (await client.get(f"/api/students/{sid}/tests", headers=owner_h)).json()
    assert [(x["test_title"].split(" · ")[1], x["score"], x["max_score"], x["finished_at"][:10]) for x in rows] == [
        ("Progress Test 1", 75, 100, today().isoformat()), ("Final Test", 120, 150, "2026-06-01")]
    assert all(x["old_id"] and x["can_delete"] for x in rows)
    # the teacher sees them but cannot remove what others typed in
    seen = (await client.get(f"/api/students/{sid}/tests", headers=th)).json()
    assert len(seen) == 2 and not any(x["can_delete"] for x in seen)
    assert (await client.delete(f"/api/students/{sid}/old-tests/{rows[0]['old_id']}", headers=th)).status_code == 403
    assert (await client.delete(f"/api/students/{sid}/old-tests/{rows[0]['old_id']}", headers=owner_h)).status_code == 204
    assert len((await client.get(f"/api/students/{sid}/tests", headers=owner_h)).json()) == 1
