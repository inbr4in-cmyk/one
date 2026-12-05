"""Owner's requests of 02.12.2026: lessons follow the group's level, the plan guess is for admins and the methodist,
staff birthdays, the support lesson's name, the dashboard for the admin only."""
from datetime import time, timedelta

from sqlalchemy import select

from app.models import Lesson, Level, Notification, Role, User, UserRole
from app.services import lesson_levels, plan
from app.services.clock import at_local, local, now, today
from tests.conftest import level_id, login, make_staff
from tests.test_core_learning import _setup

YANGI = "Янги шахар"


async def test_lessons_follow_the_groups_level_and_teacher_sees_no_plan_guess(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    tid, rid, gid, tphone = teacher.id, room.id, g["id"], teacher.phone
    ele, pre = g["level_id"], await level_id(db, "PRE")
    (await db.get(Level, pre)).name = "Elementary"  # the file plan is taken by the level's name
    await db.flush()
    assert "filled 46 rows" in await plan.seed(db)
    ids = []
    for back in (2, -1, -2):
        d = today() - timedelta(days=back)
        x = Lesson(branch_id=bid, group_id=gid, level_id=None if back < 0 else ele, teacher_id=tid, room_id=rid,
                   starts_at=at_local(d, time(15, 0)), ends_at=at_local(d, time(16, 0)))
        if back > 0:
            x.attendance_marked_at, x.plan_item_id = now(), (await plan.items(db, pre))[0].id
        db.add(x)
        await db.flush()
        ids.append(x.id)
    await db.commit()
    body = {"name": g["name"], "branch_id": bid, "level_id": pre, "teacher_id": tid, "room_id": rid, "capacity": 12,
            "status": "active", "kind": "group"}
    assert (await client.patch(f"/api/groups/{gid}", headers=owner_h, json=body)).status_code == 200
    got = {i: lv for i, lv in (await db.execute(select(Lesson.id, Lesson.level_id).where(Lesson.id.in_(ids)))).all()}
    assert got == {ids[0]: ele, ids[1]: pre, ids[2]: pre}  # the marked lesson keeps the level it was taught at

    async def week(h):
        r = await client.get(f"/api/lessons?from={today() - timedelta(days=3)}&to={today() + timedelta(days=3)}", headers=h)
        return {x["id"]: x for x in r.json()}

    w = await week(owner_h)
    assert w[ids[1]]["level_id"] == pre and w[ids[1]]["plan_title"] and w[ids[1]]["plan_guess"] is True
    th = await login(client, tphone)
    w = await week(th)
    assert w[ids[1]]["plan_title"] is None and w[ids[1]]["plan_guess"] is False  # the teacher picks the plan lesson himself
    ro = (await client.get(f"/api/lessons/{ids[1]}/attendance", headers=th)).json()
    assert len(ro["plan"]) == 46 and ro["lesson"]["plan_title"] is None
    # a methodist sees the guess like the admins
    m = await make_staff(db, "office_manager", [YANGI], "+77052020201", "Методист Декабрь")
    role = Role(code="methodist_d", name="Методист")
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=m.id, role_id=role.id))
    await db.commit()
    mh = await login(client, "+77052020201")
    w = await week(mh)
    assert w[ids[1]]["plan_guess"] is True and w[ids[1]]["plan_title"]
    # the one-off correction of lessons left on an old level
    for i in ids[1:]:
        (await db.get(Lesson, i)).level_id = None
    await db.commit()
    out = await lesson_levels.run(db, False)
    assert "2 lessons «без уровня»" in out and "would change" in out
    assert (await db.scalar(select(Lesson.level_id).where(Lesson.id == ids[1]))) is None
    out = await lesson_levels.run(db, True)
    assert "1 groups, 2 lessons listed, 2 lessons changed" in out
    assert (await db.scalar(select(Lesson.level_id).where(Lesson.id == ids[1]))) == pre
    assert "0 groups" in await lesson_levels.run(db, True)


async def test_staff_birthday_field_and_daily_note_to_admin_and_methodist(client, db, owner_h, monkeypatch):
    from app import jobs
    from tests.conftest import branch_id

    bid = await branch_id(db, YANGI)
    adm = await make_staff(db, "branch_admin", [YANGI], "+77052020301", "Админ Филиала")
    m = await make_staff(db, "office_manager", [YANGI], "+77052020302", "Методист ДР")
    role = Role(code="methodist_b", name="Методист")
    db.add(role)
    await db.flush()
    db.add(UserRole(user_id=m.id, role_id=role.id))
    await db.commit()
    adm_id, m_id = adm.id, m.id
    roles = (await client.get("/api/roles", headers=owner_h)).json()
    teacher_role = next(r["id"] for r in roles if r["code"] == "teacher")
    d = local(now()).date()
    r = await client.post("/api/staff", headers=owner_h, json={
        "full_name": "Именинник Учитель", "phone": "+77052020303", "position": "Учитель", "birth_date": d.replace(year=1995).isoformat(),
        "role_ids": [teacher_role], "branch_ids": [bid]})
    assert r.status_code in (200, 201), r.text
    uid = r.json()["id"]
    assert r.json()["birth_date"] == d.replace(year=1995).isoformat()
    r = await client.patch(f"/api/staff/{uid}", headers=owner_h, json={"birth_date": d.replace(year=1996).isoformat()})
    assert r.status_code == 200 and r.json()["birth_date"].startswith("1996")
    n = await jobs.staff_birthdays(db, d, [(d.month, d.day)])
    await db.commit()
    assert n >= 2
    for who in (adm_id, m_id):
        note = await db.scalar(select(Notification).where(Notification.user_id == who, Notification.kind == "birthday").order_by(Notification.id.desc()))
        assert note is not None and "у коллег" in note.title and "Именинник Учитель (Учитель)" in note.body
    assert await db.scalar(select(Notification.id).where(Notification.user_id == uid, Notification.kind == "birthday")) is None
    assert await jobs.staff_birthdays(db, d + timedelta(days=1), [((d + timedelta(days=1)).month, (d + timedelta(days=1)).day)]) == 0


async def test_support_lesson_is_named_support_and_dashboard_is_for_the_admin_only(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = (now() + timedelta(minutes=30)).replace(microsecond=0)
    r = await client.post("/api/lessons", headers=owner_h, json={
        "teacher_id": teacher.id, "room_id": room.id, "starts_at": s.isoformat(), "ends_at": (s + timedelta(minutes=30)).isoformat(),
        "support": True, "topic": "Speaking"})
    assert r.status_code == 201 and r.json()["group_name"] == "Support-урок · Speaking"
    adm = await make_staff(db, "branch_admin", [YANGI], "+77052020401", "Админ Дашборд")
    await db.commit()
    ah = await login(client, "+77052020401")
    for url in ("/api/dashboard", "/api/dashboard/day", "/api/dashboard/students"):
        assert (await client.get(url, headers=ah)).status_code == 403
        assert (await client.get(url, headers=owner_h)).status_code == 200


async def test_held_lessons_left_on_a_level_with_its_own_rate_are_counted_again(client, db, owner_h):
    from app.models import Accrual
    from app.services import payroll
    from tests.test_core_learning import _student

    bid, teacher, room, g = await _setup(db, client, owner_h)
    tid, rid, gid, ele = teacher.id, room.id, g["id"], g["level_id"]
    pre = await level_id(db, "PRE")
    (await db.get(Level, pre)).teacher_rate = 5000
    sid = (await _student(db, client, owner_h, bid, "Уровень Ставка", "+77052020500"))["id"]
    await client.post(f"/api/groups/{gid}/members", headers=owner_h, json={"student_id": sid, "joined_on": (today() - timedelta(days=9)).isoformat()})
    d = today() - timedelta(days=1)
    x = Lesson(branch_id=bid, group_id=gid, level_id=pre, teacher_id=tid, room_id=rid,
               starts_at=at_local(d, time(15, 0)), ends_at=at_local(d, time(16, 0)))
    db.add(x)
    await db.commit()
    lid = x.id
    r = await client.put(f"/api/lessons/{lid}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [{"student_id": sid, "status": "present"}], "reason": "позже"})
    assert r.status_code == 200, r.text
    amount = lambda: db.scalar(select(Accrual.amount).where(Accrual.kind == "lesson", Accrual.ref_id == lid))  # noqa: E731
    assert await amount() == 5000
    out = await payroll.recalc_level(db, False)
    assert out["lessons"] == 1 and out["changed"] == 1 and out["diff"] < 0 and not out["applied"]
    db.expire_all()
    assert await amount() == 5000 and (await db.get(Lesson, lid)).level_id == pre
    out = await payroll.recalc_level(db, True)
    db.expire_all()
    assert out["applied"] and await amount() == 5000 + out["diff"] and (await db.get(Lesson, lid)).level_id == ele
    assert (await payroll.recalc_level(db, True))["lessons"] == 0
    # a lesson moved to a level without a rate keeps the old 5000 until it is counted again
    acc = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_id == lid))
    right, acc.amount, acc.description = acc.amount, 5000, "Урок: IELTS 5000"
    await db.commit()
    out = await payroll.recalc_level(db, False)
    assert out["lessons"] == 1 and out["diff"] == right - 5000
    out = await payroll.recalc_level(db, True)
    db.expire_all()
    assert await amount() == right and (await payroll.recalc_level(db, True))["lessons"] == 0
