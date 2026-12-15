"""Owner's ТЗ 15.12.2026: the methodist's dashboard — every number is a list, marks, settings, parent feedback."""
from datetime import date, timedelta

from sqlalchemy import select

from app.models import (
    Attendance, Group, GroupMember, Lesson, OldTestScore, PlanItem, Role, RolePermission, Room, Student, Task, TaskAssignee,
)
from app.models.identity import UserRole
from app.services.clock import now, today
from tests.conftest import branch_id, level_id, login, make_staff

YANGI = "Янги шахар"


async def _methodist(db):
    role = Role(code="role_md_test", name="Методист", is_system=False, coin_limit=0)
    db.add(role)
    await db.flush()
    for m, a in (("methodist", "view"), ("methodist", "edit"), ("students", "view"), ("students", "view_contacts"), ("tasks", "view")):
        db.add(RolePermission(role_id=role.id, module=m, action=a, scope="network"))
    u = await make_staff(db, "teacher", [YANGI], "+77090001900", "Методист Гульмира")
    # make_staff gave the teacher role: swap it for the methodist one
    ur = await db.scalar(select(UserRole).where(UserRole.user_id == u.id))
    ur.role_id = role.id
    await db.flush()
    return u


async def test_methodist_dashboard(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    beg = await level_id(db, "BEG")
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    md = await _methodist(db)
    t = await make_staff(db, "teacher", [YANGI], "+77090001901", "Учитель Ару")
    sales = await make_staff(db, "sales", [YANGI], "+77090001902", "Продажи")
    rows = [PlanItem(level_id=beg, position=i, month=1, title=f"Unit {i}", kind="lesson") for i in range(1, 21)]
    db.add_all(rows)
    g = Group(name="Beg-1", branch_id=bid, level_id=beg, teacher_id=t.id, room_id=room.id, starts_on=today() - timedelta(days=30))
    db.add(g)
    await db.flush()
    kid = Student(full_name="Ахметов Нурсултан", branch_id=bid, level_id=beg, status="active", birth_date=date(2016, 1, 1))
    adult = Student(full_name="Взрослый Ученик", branch_id=bid, level_id=beg, status="active", birth_date=date(1990, 1, 1))
    wait = Student(full_name="Ждёт Группу", branch_id=bid, level_id=beg, status="waiting")
    db.add_all([kid, adult, wait])
    await db.flush()
    wait.created_at = now() - timedelta(days=10)
    for s in (kid, adult):
        db.add(GroupMember(group_id=g.id, student_id=s.id, joined_on=today() - timedelta(days=30)))
    # 8 past lessons: the teacher picked Unit 1 at the first and Unit 3 at the last → plus today’s: plan 9, fact 3, six behind
    base = now() - timedelta(days=9)
    lessons = []
    for i in range(8):
        at = base + timedelta(days=i)
        x = Lesson(branch_id=bid, group_id=g.id, level_id=beg, teacher_id=t.id, room_id=room.id, starts_at=at,
                   ends_at=at + timedelta(minutes=80), attendance_marked_at=at + timedelta(minutes=90), status="done")
        lessons.append(x)
    lessons[0].plan_item_id, lessons[-1].plan_item_id = rows[0].id, rows[2].id
    # one lesson today, ended 3 hours ago, not marked
    late = Lesson(branch_id=bid, group_id=g.id, level_id=beg, teacher_id=t.id, room_id=room.id,
                  starts_at=now() - timedelta(hours=4, minutes=20), ends_at=now() - timedelta(hours=3))
    db.add_all(lessons + [late])
    await db.flush()
    # the kid missed four lessons of this month (or of the last days)
    for x in lessons[-4:]:
        db.add(Attendance(lesson_id=x.id, student_id=kid.id, status="absent", marked_by=t.id))
    for x in lessons[:-4]:
        db.add(Attendance(lesson_id=x.id, student_id=kid.id, status="present", marked_by=t.id))
    task = Task(title="Подготовить материалы к Unit 5", creator_id=md.id, branch_id=bid, due_at=now() - timedelta(days=2), status="new")
    db.add(task)
    await db.flush()
    db.add(TaskAssignee(task_id=task.id, user_id=t.id))
    db.add(OldTestScore(student_id=adult.id, level_id=beg, kind="progress", number=1, score=52, max_score=100, taken_on=today()))
    await db.commit()

    mh = await login(client, md.phone)
    # the whole month so the four absences count even at the start of a month
    q = f"/api/methodist/dashboard?from={(today() - timedelta(days=12)).isoformat()}&to={today().isoformat()}"
    d = (await client.get(q, headers=mh)).json()
    cards = {c["key"]: c for c in d["cards"]}
    lists = d["lists"]
    assert cards["tasks"]["value"] == 1 and cards["tasks"]["color"] == "yellow" and len(lists["tasks_overdue"]["rows"]) == 1
    assert lists["tasks_overdue"]["rows"][0]["late_days"] == 2
    assert cards["attendance"]["value"] == len(lists["att_unmarked"]["rows"]) == 1
    assert cards["students"]["color"] == "red" and lists["students_waiting"]["rows"][0]["name"] == "Ждёт Группу"
    assert "Beg-1" in (lists["students_waiting"]["rows"][0]["fits"] or "")
    p = lists["plan_all"]["rows"][0]
    assert (p["diff"], p["status"]) == (-6, "Сильно отстаёт") and cards["plan"]["color"] == "red"
    low = lists["low_open"]["rows"]
    assert [r["name"] for r in low] == ["Взрослый Ученик"] and low[0]["score"] == "52% / 67%" and cards["low"]["value"] == 1
    ab = lists["absences"]["rows"]
    if date.today().day >= 1 and all(x.starts_at.month == now().month for x in lessons[-4:]):
        assert [r["name"] for r in ab] == ["Ахметов Нурсултан"] and ab[0]["streak"] == 4 and ab[0]["_red"]
    fb = lists["feedback_missing"]["rows"]
    assert [r["name"] for r in fb] == ["Ахметов Нурсултан"]  # the adult is not in the 6–16 list
    assert d["can_edit"] is True

    # marks: a decision on the low score, «связались» about the absences
    r = await client.put("/api/methodist/marks", headers=mh, json={"kind": "low", "student_id": adult.id, "ref": low[0]["_ref"],
                                                                  "decision": "retake", "due_on": today().isoformat()})
    assert r.status_code == 200 and r.json()["status"] == "work"
    r = await client.put("/api/methodist/marks", headers=mh, json={"kind": "low", "student_id": kid.id, "ref": low[0]["_ref"], "status": "closed"})
    assert r.status_code in (400, 404)
    r = await client.put("/api/methodist/marks", headers=mh, json={"kind": "absence", "student_id": kid.id, "ref": today().strftime("%Y-%m"),
                                                                  "contacted": True, "comment": "мама сказала болел"})
    assert r.status_code == 200
    # the teacher writes the parent feedback in the student's card
    th = await login(client, t.phone)
    r = await client.post(f"/api/students/{kid.id}/parent-feedback", headers=th,
                          json={"given_on": today().isoformat(), "method": "call", "text": "Хорошо читает, подтянуть грамматику"})
    assert r.status_code == 201, r.text
    assert (await client.get(f"/api/students/{kid.id}/parent-feedback", headers=th)).json()["items"][0]["method_title"] == "Звонок"
    d = (await client.get(q, headers=mh)).json()
    cards = {c["key"]: c for c in d["cards"]}
    assert cards["low"]["value"] == 0 and cards["feedback"]["value"] == "100%"
    assert cards["absences"]["value"] == 0

    # filters: another teacher has nothing; the export is an Excel file
    d = (await client.get(q + f"&teacher_id={sales.id}", headers=mh)).json()
    assert d["lists"]["plan_all"]["rows"] == []
    x = await client.get(f"/api/methodist/export?list=plan_all&from={(today() - timedelta(days=12)).isoformat()}", headers=mh)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    # thresholds are changed in the settings: six behind is only «Отстаёт» with «сильно» at 7
    st = d["settings"] | {"plan_far": 7}
    assert (await client.put("/api/methodist/settings", headers=mh, json=st)).status_code == 200
    d = (await client.get(q, headers=mh)).json()
    assert d["lists"]["plan_all"]["rows"][0]["status"] == "Отстаёт"

    # a teacher and a sales manager do not see the dashboard; the owner does
    assert (await client.get(q, headers=th)).status_code == 403
    assert (await client.get(q, headers=await login(client, sales.phone))).status_code == 403
    assert (await client.get(q, headers=owner_h)).status_code == 200
    # a stranger teacher cannot write feedback about someone else's student
    other = await make_staff(db, "teacher", [YANGI], "+77090001903", "Чужой учитель")
    await db.commit()
    r = await client.post(f"/api/students/{kid.id}/parent-feedback", headers=await login(client, other.phone),
                          json={"given_on": today().isoformat(), "method": "call", "text": "ok ok ok"})
    assert r.status_code in (403, 404)


async def test_returned_task_is_marked(db, client, owner_h):
    t = await make_staff(db, "teacher", [YANGI], "+77090001911", "Учитель Возврат")
    await db.commit()
    r = await client.post("/api/tasks", headers=owner_h, json={"title": "Проверить тетради", "assignee_ids": [t.id]})
    tid = r.json()["id"]
    th = await login(client, t.phone)
    assert (await client.patch(f"/api/tasks/{tid}", headers=th, json={"status": "review"})).status_code == 200
    assert (await client.patch(f"/api/tasks/{tid}", headers=owner_h, json={"status": "in_progress"})).status_code == 200
    d = (await client.get("/api/methodist/dashboard", headers=owner_h)).json()
    row = next(r for r in d["lists"]["tasks_open"]["rows"] if r["_id"] == tid)
    assert row["status"] == "Возвращена на доработку"
