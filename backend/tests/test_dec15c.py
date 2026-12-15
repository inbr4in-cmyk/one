"""Owner, 15.12.2026: one common chat of all the staff."""
from sqlalchemy import select

from app.models import Chat, ChatMember
from app.services.chats import STAFF_CHAT_KEY, sync_staff_chat
from tests.conftest import login, make_staff

YANGI = "Янги шахар"


async def test_common_staff_chat(db, client, owner_h):
    t = await make_staff(db, "teacher", [YANGI], "+77080001701", "Учитель Чат")
    s = await make_staff(db, "sales", [YANGI], "+77080001702", "Продажник Чат")
    await db.commit()
    r1 = await sync_staff_chat(db)
    await db.commit()
    assert r1["added"] >= 3
    again = await sync_staff_chat(db)
    assert again["added"] == 0 and all(x["added"] == 0 for x in again["branches"].values())  # the second run changes nothing
    from app.models import Branch
    yangi = await db.scalar(select(Branch).where(Branch.name == YANGI))
    bchat = await db.get(Chat, again["branches"][yangi.id]["chat_id"])
    assert bchat.title == f"Сотрудники — {YANGI}"
    assert await db.scalar(select(ChatMember.id).where(ChatMember.chat_id == bchat.id, ChatMember.user_id == t.id, ChatMember.left_on.is_(None)))
    chat = await db.scalar(select(Chat).where(Chat.direct_key == STAFF_CHAT_KEY))
    th = await login(client, t.phone)
    lst = (await client.get("/api/chats", headers=th)).json()
    items = lst["items"] if isinstance(lst, dict) else lst
    assert chat.id in [c["id"] for c in items]
    r = await client.post(f"/api/chats/{chat.id}/messages", headers=th, json={"text": "Всем привет"})
    assert r.status_code == 201, r.text
    # a dismissed employee leaves the chat
    s.is_active = False
    await db.commit()
    assert (await sync_staff_chat(db))["removed"] == 1
    await db.commit()
    m = await db.scalar(select(ChatMember).where(ChatMember.chat_id == chat.id, ChatMember.user_id == s.id))
    assert m.left_on is not None


async def test_map_passed_date_and_birth_date_check(db, client, owner_h):
    from datetime import timedelta

    from app.models import Attendance, Lesson, OldTestScore, Room, Student
    from app.services.clock import now, today
    from tests.conftest import branch_id, level_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, YANGI)
    s = await _student(db, client, owner_h, bid, name="Карта Пройден", phone="+77051117801")
    teacher = await make_staff(db, "teacher", [YANGI], "+77080001801", "Учитель Карта")
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    beg = await level_id(db, "BEG")
    at = now() - timedelta(days=40)
    lesson = Lesson(branch_id=bid, level_id=beg, teacher_id=teacher.id, room_id=room.id, starts_at=at, ends_at=at + timedelta(hours=1))
    db.add(lesson)
    await db.flush()
    db.add(Attendance(lesson_id=lesson.id, student_id=s["id"], status="present", marked_by=teacher.id))
    await db.commit()
    m = (await client.get(f"/api/students/{s['id']}/map", headers=owner_h)).json()
    row = next(x for x in m["levels"] if x["id"] == beg)
    assert row["state"] == "done" and row["ended_on"] == (today() - timedelta(days=40)).isoformat()
    # a Final Test typed in later moves the date
    db.add(OldTestScore(student_id=s["id"], level_id=beg, kind="final", number=1, score=80, taken_on=today() - timedelta(days=30)))
    await db.commit()
    m = (await client.get(f"/api/students/{s['id']}/map", headers=owner_h)).json()
    assert next(x for x in m["levels"] if x["id"] == beg)["ended_on"] == (today() - timedelta(days=30)).isoformat()
    # a birth date in the future is refused; one typed before shows no negative age
    r = await client.patch(f"/api/students/{s['id']}", headers=owner_h, json={"birth_date": (today() + timedelta(days=2)).isoformat()})
    assert r.status_code == 400 and "дату рождения" in r.text
    (await db.get(Student, s["id"])).birth_date = today() + timedelta(days=2)
    await db.commit()
    assert (await client.get(f"/api/students/{s['id']}", headers=owner_h)).json()["age"] is None
