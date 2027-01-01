"""«Школа не работает» and mass cancelling (owner's ТЗ 01.01.2027)."""

from datetime import date, time, timedelta

from sqlalchemy import func, select

from app.models import ChatMessage, Lesson, SchoolClosure, Student, Task
from app.services import closures as cl
from app.services.clock import at_local, local, today
from tests.conftest import branch_id, login, make_staff
from tests.test_core_learning import YANGI, _setup


def _next(weekday: int, after: int = 7) -> date:
    d = today() + timedelta(days=after)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


async def test_closure_cancels_keeps_and_lifts(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    r = await client.post("/api/students", headers=owner_h, json={
        "full_name": "Каникулы Айя", "phone": "+77051230001", "branch_id": bid,
        "guardians": [{"full_name": "Мама Айи", "phone": "+77051230002", "relation": "мама"}]})
    sid = r.json()["id"]
    s = await db.get(Student, sid)
    s.status = "active"
    await db.commit()
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": sid})
    r = await client.post(f"/api/groups/{g['id']}/schedule", headers=owner_h, json={
        "weekdays": [0, 2, 4], "start_time": "16:00", "end_time": "17:30", "room_id": room.id, "valid_from": today().isoformat()})
    assert r.status_code == 201, r.text
    mon = _next(0)
    wed, fri = mon + timedelta(days=2), mon + timedelta(days=4)
    lessons = {local(x.starts_at).date(): x for x in await db.scalars(select(Lesson).where(Lesson.group_id == g["id"]))}
    # one lesson on Wednesday was cancelled by hand before: it must not come back when the mark is lifted
    manual = lessons[wed]
    assert (await client.post(f"/api/lessons/{manual.id}/cancel", headers=owner_h, json={"reason": "Учитель заболел"})).status_code == 200

    rng = {"date_from": mon.isoformat(), "date_to": fri.isoformat(), "branch_id": None}
    p = (await client.post("/api/closures/preview", headers=owner_h, json=rng)).json()
    assert p["total"] == 2 and {x["day"] for x in p["rows"]} == {mon.isoformat(), fri.isoformat()}
    # a branch admin closes only their branch, never the whole school
    ba = await make_staff(db, "branch_admin", [YANGI], "+77020009001", "Админ филиала")
    await db.commit()
    bh = await login(client, ba.phone)
    body = {**rng, "kind": "vacation", "reason": "Новогодние каникулы"}
    assert (await client.post("/api/closures", headers=bh, json=body)).status_code == 400
    teach_h = await login(client, teacher.phone)
    assert (await client.post("/api/closures", headers=teach_h, json={**body, "branch_id": bid})).status_code == 403
    r = await client.post("/api/closures", headers=bh, json={**body, "branch_id": bid})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["lessons"] == 2 and c["label"] == "Каникулы: Новогодние каникулы"
    x = lessons[mon]
    await db.refresh(x)
    assert x.status == "cancelled" and x.closure_id == c["id"] and x.cancel_reason == "Каникулы: Новогодние каникулы"
    # attendance cannot be marked; a new lesson by hand on that day is refused
    assert (await client.put(f"/api/lessons/{x.id}/attendance", headers=owner_h, json={"topic": "t", "marks": []})).status_code == 400
    r = await client.post("/api/lessons", headers=owner_h, json={
        "group_id": g["id"], "teacher_id": teacher.id, "room_id": room.id,
        "starts_at": at_local(mon, time(10)).isoformat(), "ends_at": at_local(mon, time(11)).isoformat()})
    assert r.status_code == 409 and "Школа не работает" in r.text
    listed = (await client.get(f"/api/closures?date_from={mon}&date_to={fri}", headers=teach_h)).json()
    assert [i["id"] for i in listed["items"]] == [c["id"]] and listed["can_edit"] is False

    # the message to the student and the parent, once
    assert (await cl.notify(db)) == 2
    await db.commit()
    assert (await cl.notify(db)) == 0
    texts = list(await db.scalars(select(ChatMessage.text).where(ChatMessage.text.contains("Новогодние каникулы"))))
    assert len(texts) == 2 and "Уроки продолжаются с" in texts[0]

    # lifting the mark brings back its lessons only
    r = await client.delete(f"/api/closures/{c['id']}", headers=bh)
    assert r.status_code == 200 and r.json()["lessons_back"] == 2
    await db.refresh(x)
    await db.refresh(manual)
    assert x.status == "planned" and x.closure_id is None and manual.status == "cancelled"
    audit = [a for (a,) in (await db.execute(select(func.count()).select_from(__import__("app.models", fromlist=["AuditLog"]).AuditLog)
                                              .where(__import__("app.models", fromlist=["AuditLog"]).AuditLog.action.like("closure.%"))))]
    assert audit == [2]


async def test_generated_lessons_on_closed_days_and_bulk_cancel(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    far = _next(1, 14)  # the mark comes first, the group's schedule later
    r = await client.post("/api/closures", headers=owner_h, json={"date_from": far.isoformat(), "date_to": far.isoformat(),
                                                                   "branch_id": None, "kind": "holiday", "reason": "Праздник"})
    assert r.status_code == 201 and r.json()["lessons"] == 0
    r = await client.post(f"/api/groups/{g['id']}/schedule", headers=owner_h, json={
        "weekdays": [1, 3], "start_time": "10:00", "end_time": "11:00", "room_id": room.id, "valid_from": today().isoformat()})
    assert r.status_code == 201
    x = await db.scalar(select(Lesson).where(Lesson.group_id == g["id"], Lesson.starts_at == at_local(far, time(10))))
    assert x is not None and x.status == "cancelled" and x.closure_id and x.cancel_reason == "Праздник: Праздник"
    # mass cancel: a teacher's lessons of one week, with one reason
    d1 = _next(1)
    rng = {"date_from": d1.isoformat(), "date_to": (d1 + timedelta(days=3)).isoformat(), "branch_id": bid, "teacher_id": teacher.id}
    p = (await client.post("/api/lessons/bulk-cancel?preview=true", headers=owner_h, json=rng)).json()
    assert p["total"] == 2
    assert (await client.post("/api/lessons/bulk-cancel", headers=owner_h, json=rng)).status_code == 400  # a reason is needed
    r = await client.post("/api/lessons/bulk-cancel", headers=owner_h, json={**rng, "reason": "Учитель на курсах"})
    assert r.status_code == 200 and r.json()["cancelled"] == 2


async def test_holiday_question_three_days_before(db, client, owner_h):
    await make_staff(db, "branch_admin", [YANGI], "+77020009002", "Админ")
    await db.commit()
    t = at_local(date(2027, 3, 18), time(9, 30))
    assert await cl.ask(db, t) == 1
    assert await cl.ask(db, t) == 0
    task = await db.scalar(select(Task).where(Task.auto_kind == "closure_ask"))
    assert "с 21.03 по 23.03" in task.title.lower() and "Наурыз" in task.title and task.link_id == 202703213
    # a day already marked by the school is not asked
    db.add(SchoolClosure(kind="holiday", reason="Рождество", date_from=date(2027, 1, 7), date_to=date(2027, 1, 7),
                         created_by=task.creator_id))
    await db.flush()
    assert await cl.ask(db, at_local(date(2027, 1, 4), time(10))) == 0
    assert await branch_id(db, YANGI)
