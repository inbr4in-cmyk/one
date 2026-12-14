"""Owner, 14.12.2026: a full group (12 of 12) takes no trial visitors."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Group, Lesson, Room
from app.services.clock import now
from tests.conftest import branch_id, level_id, login, make_staff

YANGI = "Янги шахар"


async def test_no_trial_in_a_full_group(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080001401", "Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77080001402", "Учитель")
    sh = await login(client, sales.phone)
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "FULL-1", "branch_id": bid,
                                                                 "level_id": await level_id(db, "ELE"), "teacher_id": teacher.id})).json()
    grp = await db.get(Group, g["id"])
    grp.capacity = 1
    room = await db.scalar(select(Room).where(Room.branch_id == bid).order_by(Room.capacity.desc()))
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(days=1), ends_at=now() + timedelta(days=1, hours=1))
    db.add(lesson)
    await db.commit()
    leads = [(await client.post("/api/crm/leads", headers=sh, json={"full_name": f"Пробный {i}", "phone": f"+7701777140{i}",
                                                                   "branch_id": bid})).json() for i in range(2)]
    assert (await client.post(f"/api/crm/leads/{leads[0]['id']}/trial", headers=sh, json={"lesson_id": lesson.id})).status_code == 200
    r = await client.post(f"/api/crm/leads/{leads[1]['id']}/trial", headers=sh, json={"lesson_id": lesson.id})
    assert r.status_code == 409 and "В группе нет мест" in r.text


async def test_speaking_club_topic_by_the_methodist_and_the_speakers_report(db, client, owner_h):
    from app.models import Lesson
    from app.services.clock import today
    from tests.test_core_learning import _setup

    bid, teacher, room, _ = await _setup(db, client, owner_h)
    club = (await client.post("/api/groups", headers=owner_h, json={
        "name": "Speaking club", "branch_id": bid, "teacher_id": teacher.id, "room_id": room.id, "kind": "club"})).json()
    assert (await client.post(f"/api/groups/{club['id']}/schedule", headers=owner_h, json={
        "weekdays": [0, 1, 2, 3, 4, 5, 6], "start_time": "07:00", "end_time": "07:50", "room_id": room.id,
        "valid_from": today().isoformat()})).status_code == 201
    lesson = await db.scalar(select(Lesson).where(Lesson.group_id == club["id"]).order_by(Lesson.starts_at))
    lesson.starts_at, lesson.ends_at = now() - timedelta(minutes=5), now() + timedelta(minutes=45)
    lid = lesson.id
    await db.commit()
    th = await login(client, teacher.phone)
    # the speaker may not set the plan; the owner (or a methodist) does
    assert (await client.put(f"/api/lessons/{lid}/plan-topic", headers=th, json={"topic": "Travel"})).status_code == 403
    r = await client.put(f"/api/lessons/{lid}/plan-topic", headers=owner_h, json={"topic": "Travel"})
    assert r.status_code == 200 and r.json()["plan_topic"] == "Travel"
    roster = (await client.get(f"/api/lessons/{lid}/attendance", headers=owner_h)).json()
    assert roster["can_plan_topic"] is True and roster["lesson"]["plan_topic"] == "Travel"
    # after the lesson: by the plan or not is a must, and «not» needs the reason
    r = await client.put(f"/api/lessons/{lid}/attendance", headers=th, json={"topic": "Travel stories", "marks": []})
    assert r.status_code == 400 and "по плану" in r.text
    r = await client.put(f"/api/lessons/{lid}/attendance", headers=th, json={"topic": "Food", "marks": [], "on_plan": False})
    assert r.status_code == 400 and "почему" in r.text
    r = await client.put(f"/api/lessons/{lid}/attendance", headers=th,
                         json={"topic": "Food", "marks": [], "on_plan": False, "off_plan_note": "Пришли новички, взяли тему проще"})
    assert r.status_code == 200, r.text
    les = r.json()["lesson"]
    assert les["plan_topic"] == "Travel" and les["topic"] == "Food" and les["on_plan"] is False and les["off_plan_note"].startswith("Пришли")
