"""Owner, 10.12.2026: a course can be removed; tests for the staff in «Обучение» with the roles picked by the admin."""
import json

from sqlalchemy import func, select

from app.models import StaffTest, StaffTestAttempt
from app.services import staff_test_import
from tests.conftest import login, make_staff

Q = [{"kind": "single", "text": "Цена группы?", "options": ["25 000", "33 500"], "correct": 1, "points": 2},
     {"kind": "single", "text": "Цена индива?", "options": ["55 000", "40 000"], "correct": 0, "points": 2},
     {"kind": "text", "text": "Ответьте клиенту", "points": 10, "rubric": "Эмпатия 0–2"}]


async def test_a_course_is_removed_by_the_admin_only(client, db, owner_h):
    sales = await make_staff(db, "sales", ["Янги шахар"], "+77015550201", "Продажи")
    sh = await login(client, sales.phone)
    cid = (await client.post("/api/training/courses", headers=owner_h, json={"title": "Скрипты"})).json()["id"]
    assert (await client.delete(f"/api/training/courses/{cid}", headers=sh)).status_code == 403
    assert (await client.delete(f"/api/training/courses/{cid}", headers=owner_h)).status_code == 204
    assert all(c["id"] != cid for c in (await client.get("/api/training/courses", headers=owner_h)).json())
    assert (await client.get(f"/api/training/courses/{cid}", headers=owner_h)).status_code == 404


async def test_staff_test_for_the_picked_roles(client, db, owner_h):
    sales = await make_staff(db, "sales", ["Янги шахар"], "+77015550202", "Продажи")
    teacher = await make_staff(db, "teacher", ["Янги шахар"], "+77015550203", "Учитель")
    sh, th = await login(client, sales.phone), await login(client, teacher.phone)
    body = {"title": "Тест менеджера", "role_codes": ["sales"], "minutes": 40, "is_published": True, "scale": "13–14 — отлично",
            "variants": [{"name": "А", "questions": Q}, {"name": "В", "questions": Q}]}
    assert (await client.post("/api/training/tests", headers=sh, json=body)).status_code == 403
    r = await client.post("/api/training/tests", headers=owner_h, json=body)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    # the teacher's role was not picked: he neither sees nor starts it
    assert (await client.get("/api/training/tests", headers=th)).json()["items"] == []
    assert (await client.post(f"/api/training/tests/{tid}/start", headers=th)).status_code == 404
    seen = (await client.get("/api/training/tests", headers=sh)).json()
    assert [x["id"] for x in seen["items"]] == [tid] and seen["items"][0]["can_start"] and not seen["can_edit"]
    assert (await client.get(f"/api/training/tests/{tid}", headers=sh)).status_code == 403  # the key is the admin's
    p = (await client.post(f"/api/training/tests/{tid}/start", headers=sh)).json()
    assert p["status"] == "in_progress" and p["deadline"] and len(p["questions"]) == 3
    assert "correct" not in json.dumps(p) and "rubric" not in json.dumps(p)
    q1, q2, q3 = (q["id"] for q in p["questions"])
    assert (await client.put(f"/api/training/test-attempts/{p['id']}/answers", headers=sh, json={"answers": {q1: 1}})).status_code == 200
    again = (await client.post(f"/api/training/tests/{tid}/start", headers=sh)).json()  # the page was reloaded
    assert again["id"] == p["id"] and again["answers"] == {q1: 1}
    assert (await client.get(f"/api/training/test-attempts/{p['id']}", headers=th)).status_code == 404
    done = (await client.post(f"/api/training/test-attempts/{p['id']}/finish", headers=sh,
                              json={"answers": {q2: 1, q3: "Понимаю вас. Давайте сравним форматы."}})).json()
    assert done["status"] == "needs_review" and done["score"] is None  # the points come after the written task is checked
    assert (await client.post(f"/api/training/tests/{tid}/start", headers=sh)).status_code == 409
    # the admin checks
    res = (await client.get(f"/api/training/tests/{tid}/results", headers=owner_h)).json()
    assert len(res["items"]) == 1 and res["items"][0]["auto_score"] == 2 and res["items"][0]["status"] == "needs_review"
    assert (await client.get(f"/api/training/tests/{tid}/results", headers=sh)).status_code == 403
    sheet = (await client.get(f"/api/training/test-attempts/{p['id']}/review", headers=owner_h)).json()
    assert [q["right"] for q in sheet["questions"]] == [True, False, None] and sheet["questions"][2]["rubric"] == "Эмпатия 0–2"
    assert (await client.put(f"/api/training/test-attempts/{p['id']}/review", headers=sh, json={"marks": {q3: 8}})).status_code == 403
    assert (await client.put(f"/api/training/test-attempts/{p['id']}/review", headers=owner_h, json={"marks": {q3: 11}})).status_code == 400
    r = await client.put(f"/api/training/test-attempts/{p['id']}/review", headers=owner_h, json={"marks": {q3: 8}, "comment": "Хорошо"})
    assert r.status_code == 200 and r.json() == {"score": 10, "status": "done"}
    mine = (await client.get("/api/training/tests", headers=sh)).json()["items"][0]
    assert mine["mine"]["score"] == 10 and mine["mine"]["max_score"] == 14 and mine["can_start"] is False
    # one more try only when the admin allows it; the other variant comes
    assert (await client.post(f"/api/training/test-attempts/{p['id']}/retake", headers=owner_h)).status_code == 200
    p2 = (await client.post(f"/api/training/tests/{tid}/start", headers=sh)).json()
    assert p2["id"] != p["id"] and p2["variant"] != p["variant"]
    # a variant that was taken cannot be dropped; the test goes to the archive with its results kept
    assert (await client.put(f"/api/training/tests/{tid}", headers=owner_h, json={**body, "variants": body["variants"][:1]})).status_code == 409
    assert (await client.delete(f"/api/training/tests/{tid}", headers=owner_h)).status_code == 204
    assert (await client.get("/api/training/tests", headers=sh)).json()["items"] == []
    assert len(list(await db.scalars(select(StaffTestAttempt).where(StaffTestAttempt.test_id == tid)))) == 2


async def test_staff_tests_are_loaded_from_files(db, tmp_path):
    one = {"title": "Қорытынды тест", "suggested_roles": ["sales", "Офис-менеджер", "нет такой"], "minutes": 45,
           "grading": [{"range": "45–50", "label": "өте жақсы"}],
           "questions": [{"text": "Баға?", "options": ["1", "2", "3", "4"], "correct": 1, "points": 2}],
           "open_tasks": [{"title": "Практика 1", "text": "Жауап жазыңыз", "points": 10, "rubric": [{"criterion": "Тон", "points": "0–2"}]}]}
    for letter in "AB":
        (tmp_path / f"manager-test-{letter}.json").write_text(json.dumps(one), encoding="utf-8")
    (tmp_path / "bad.json").write_text(json.dumps({"title": "Плохой", "questions": [{"text": "?", "options": ["1"], "correct": 3}]}), encoding="utf-8")
    pre = await staff_test_import.run(db, str(tmp_path), False)
    assert pre["loaded"][0]["variants"] == ["A", "B"] and pre["loaded"][0]["max_score"] == [12, 12]
    assert pre["loaded"][0]["roles"] == ["sales", "office_manager"] and pre["loaded"][0]["unknown_roles"] == ["нет такой"]
    assert "bad.json" in pre["errors"] and await db.scalar(select(StaffTest.id)) is None
    await staff_test_import.run(db, str(tmp_path), True)
    t = await db.scalar(select(StaffTest))
    assert t.is_published and t.minutes == 45 and "45–50" in t.scale and t.variants[0]["questions"][1]["rubric"] == "Тон: 0–2"
    assert (await staff_test_import.run(db, str(tmp_path), True))["loaded"] == []  # a second run adds nothing


async def test_tax_is_taken_at_the_settlement_like_a_fine(client, db, owner_h):
    """Owner, 10.12.2026: the tax is typed when the person is paid and is taken off the pay."""
    from app.models import Accrual
    from app.services.clock import period_of, today
    from tests.conftest import branch_id

    bid = await branch_id(db, "Янги шахар")
    u = await make_staff(db, "sales", ["Янги шахар"], "+77015550204", "Продажи")
    period = period_of(today())
    r = await client.post("/api/payroll/adjust", headers=owner_h, json={"user_id": u.id, "branch_id": bid, "kind": "salary", "amount": 200000, "description": "Оклад", "period": period})
    assert r.status_code == 201, r.text
    r = await client.post("/api/payroll/payouts", headers=owner_h, json={"user_id": u.id, "branch_id": bid, "period": period,
                                                                         "lines": [{"part": "salary", "amount": 200000}], "tax": {"amount": 20000}})
    assert r.status_code == 201, r.text
    parts = {p["part"]: p for p in r.json()["parts"]}
    assert parts["tax"]["title"] == "Налог" and parts["tax"]["accrued"] == -20000 and parts["tax"]["left"] == 0 and r.json()["balance"] == 0
    a = await db.scalar(select(Accrual).where(Accrual.user_id == u.id, Accrual.kind == "tax"))
    assert a.amount == -20000 and a.description == "Налог"
    assert r.json()["payouts"][0]["total"] == 180000
    # by hand too, in «Начисление»
    r = await client.post("/api/payroll/adjust", headers=owner_h, json={"user_id": u.id, "branch_id": bid, "kind": "tax", "amount": 5000, "description": "Налог", "period": period})
    assert r.status_code == 201 and r.json()["amount"] == -5000


async def test_three_a_day_are_the_norm_and_the_bonus_starts_with_the_fourth(client, db, owner_h, monkeypatch):
    """Owner, 10.12.2026: three trial visits (and three sales) a day are covered by the salary."""
    from datetime import date, timedelta

    from app.models import Accrual, Lesson, Room
    from app.services import payroll
    from app.services.clock import now
    from tests.conftest import branch_id, level_id

    monkeypatch.setattr(payroll, "NORM_FROM", date(2026, 1, 1))
    bid = await branch_id(db, "Янги шахар")
    sales = await make_staff(db, "sales", ["Янги шахар"], "+77015550205", "Продажи")
    other = await make_staff(db, "sales", ["Янги шахар"], "+77015550206", "Продажи 2")
    teacher = await make_staff(db, "teacher", ["Янги шахар"], "+77015550207", "Учитель")
    sh, oh, th = await login(client, sales.phone), await login(client, other.phone), await login(client, teacher.phone)
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "EL-9", "branch_id": bid, "level_id": await level_id(db, "ELE"),
                                                                 "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(minutes=30), ends_at=now() + timedelta(minutes=120))
    db.add(lesson)
    await db.flush()
    leads = []
    for i, h in enumerate([sh, sh, sh, sh, sh, oh]):
        lead = (await client.post("/api/crm/leads", headers=h, json={"full_name": f"Лид {i}", "phone": f"+7701777660{i}", "branch_id": bid})).json()
        assert (await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=h, json={"lesson_id": lesson.id})).status_code == 200
        leads.append(lead["id"])
    lesson.starts_at = now() - timedelta(minutes=5)
    await db.flush()
    for _ in range(2):  # marking again changes nothing
        r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th,
                             json={"topic": "Тема", "marks": [{"lead_id": i, "status": "present", "trial_level_id": await level_id(db, "ELE"), "trial_note": "Читает, говорит слабо: Elementary"} for i in leads]})
        assert r.status_code == 200, r.text
    mine = sorted(a.amount for a in await db.scalars(select(Accrual).where(Accrual.kind == "trial_visit", Accrual.user_id == sales.id)))
    assert mine == [0, 0, 0, 2000, 2000]  # five came: three in the norm, the fourth and the fifth bring the bonus
    theirs = list(await db.scalars(select(Accrual).where(Accrual.kind == "trial_visit", Accrual.user_id == other.id)))
    assert [a.amount for a in theirs] == [0] and "в норме" in theirs[0].description  # everyone has his own three
    # the same count for the sales of a day
    d = date(2026, 12, 15)
    for n in range(4):
        norm = await payroll.in_daily_norm(db, other.id, "sale", d, ("payment", 900 + n))
        assert norm is (n < 3)
        await payroll.accrue_once(db, user_id=other.id, kind="sale", amount=0 if norm else 2000, ref=("payment", 900 + n), on=d,
                                  branch_id=bid, description="Продажа после пробного")
    assert await payroll.in_daily_norm(db, other.id, "sale", d + timedelta(days=1), ("payment", 999)) is True
    # the table on the dashboard: the days of the month, trial visits and sales apart
    t = (await client.get(f"/api/dashboard/norm?month={d.isoformat()[:7]}", headers=owner_h)).json()
    sale = next(s for s in t["sections"] if s["kind"] == "sale")
    assert [p["name"] for p in sale["people"]] == [other.full_name] and t["norm"] == 3
    cell = sale["days"][0]["cells"][0]
    assert sale["days"][0]["day"] == d.isoformat() and cell["n"] == 4 and cell["over"] == 1 and cell["bonus"] == 2000
    assert sale["totals"] == [{"n": 4, "over": 1, "bonus": 2000}]
    from app.services.clock import today
    t = (await client.get(f"/api/dashboard/norm?month={today().isoformat()[:7]}", headers=owner_h)).json()
    trial = next(s for s in t["sections"] if s["kind"] == "trial_visit")
    by = dict(zip([p["id"] for p in trial["people"]], trial["totals"]))
    assert by[sales.id] == {"n": 5, "over": 2, "bonus": 4000} and by[other.id] == {"n": 1, "over": 0, "bonus": 0}
    assert "Лид 0" in next(c for c in trial["days"][0]["cells"] if c and c["n"] == 5)["names"]
    assert (await client.get("/api/dashboard/norm", headers=sh)).status_code == 403


async def test_the_norm_from_the_first_of_december_counts_the_past_days_again(db, monkeypatch):
    """Owner, 10.12.2026: the norm counts from 01.12; bonuses already written since then are counted again."""
    from datetime import date

    from app.models import Accrual
    from app.services import payroll
    from tests.conftest import branch_id

    bid = await branch_id(db, "Янги шахар")
    a = await make_staff(db, "sales", ["Янги шахар"], "+77015550211", "Продажи А")
    b = await make_staff(db, "sales", ["Янги шахар"], "+77015550212", "Продажи Б")
    aid, bid2, an, bn = a.id, b.id, a.full_name, b.full_name
    for uid, day, n in ((aid, date(2026, 12, 3), 5), (aid, date(2026, 12, 4), 2), (bid2, date(2026, 12, 3), 3), (aid, date(2026, 11, 30), 4)):
        for i in range(n):
            await payroll.accrue_once(db, user_id=uid, kind="trial_visit", amount=2000, ref=("lead", uid * 1000 + day.day * 10 + i),
                                      on=day, branch_id=bid, description=f"Пробный урок: Лид {i}")
    await db.commit()
    monkeypatch.setattr(payroll, "NORM_FROM", date(2026, 12, 1))
    seen = await payroll.recalc_norm(db, False)
    assert seen["changed"] == 8 and seen["diff"] == -16000 and not seen["applied"]
    assert seen["by_person"] == {an: -10000, bn: -6000}
    assert await db.scalar(select(func.sum(Accrual.amount)).where(Accrual.kind == "trial_visit")) == 28000  # nothing changed
    done = await payroll.recalc_norm(db, True)
    assert done["changed"] == 8 and done["applied"]
    left = {(x.user_id, x.day): 0 for x in await db.scalars(select(Accrual).where(Accrual.kind == "trial_visit"))}
    for x in await db.scalars(select(Accrual).where(Accrual.kind == "trial_visit")):
        left[(x.user_id, x.day)] += x.amount
    assert left == {(aid, date(2026, 12, 3)): 4000, (aid, date(2026, 12, 4)): 0, (bid2, date(2026, 12, 3)): 0,
                    (aid, date(2026, 11, 30)): 8000}  # November is not touched
    assert (await payroll.recalc_norm(db, True))["changed"] == 0  # a second run finds nothing
