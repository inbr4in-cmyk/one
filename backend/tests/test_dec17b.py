"""Targetologist (owner, 17.12.2026): «Реклама» with its own right, without the school's finances."""
from tests.conftest import login, make_staff


async def test_ads_right_without_finance(db, client, owner_h):
    r = await client.post("/api/roles", headers=owner_h, json={"name": "Таргетолог", "code": "role_target", "permissions": [
        {"module": "ads", "action": "view", "scope": "network"}, {"module": "ads", "action": "sync", "scope": "network"},
        {"module": "content", "action": "view", "scope": "network"}]})
    assert r.status_code == 201, r.text
    u = await make_staff(db, "role_target", ["Янги шахар"], "+77090003001", "Таргетолог")
    await db.commit()
    h = await login(client, u.phone)
    d = await client.get("/api/ads/dashboard?days=7", headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["crm"]["revenue"] is None and d.json()["total"]["roas"] is None
    assert (await client.get("/api/ads/report", headers=h)).status_code == 200
    assert (await client.post("/api/ads/sync", headers=h)).status_code == 400  # Meta not connected in tests: allowed, but no key
    assert (await client.get("/api/dashboard", headers=h)).status_code == 403
    assert (await client.get("/api/payments", headers=h)).status_code == 403
    # the owner still sees the money of the ads
    o = (await client.get("/api/ads/dashboard?days=7", headers=owner_h)).json()
    assert o["crm"]["revenue"] is not None
    # a teacher has neither
    t = await make_staff(db, "teacher", ["Янги шахар"], "+77090003002", "Учитель")
    await db.commit()
    assert (await client.get("/api/ads/dashboard", headers=await login(client, t.phone))).status_code == 403


async def test_sales_notices_only_crm_and_tasks(db, client):
    """Owner 17.12.2026: the sales department sees only CRM / lead notices and its own tasks."""
    from app.models import Notification
    from app.services.messaging import notify_user

    u = await make_staff(db, "sales", ["Янги шахар"], "+77090003003", "Продажник")
    adm = await make_staff(db, "branch_admin", ["Янги шахар"], "+77090003004", "Админ")
    for k in ("lead", "task", "news", "payroll", "complaint", "inbox"):
        await notify_user(db, u.id, k, f"t {k}")
        await notify_user(db, adm.id, k, f"t {k}")
    db.add(Notification(user_id=u.id, at=__import__("datetime").datetime.now(__import__("datetime").UTC), kind="news", title="old"))
    await db.commit()
    d = (await client.get("/api/notifications", headers=await login(client, u.phone))).json()
    assert sorted(i["kind"] for i in d["items"]) == ["inbox", "lead", "task"] and d["unread"] == 3
    d = (await client.get("/api/notifications", headers=await login(client, adm.phone))).json()
    # owner 17.12.2026 (later): the branch admin gets nothing about incoming messages and leads
    assert sorted(i["kind"] for i in d["items"]) == ["complaint", "news", "payroll", "task"]
    # older such notices are hidden too, and the pop-up alert is not sent
    db.add(Notification(user_id=adm.id, at=__import__("datetime").datetime.now(__import__("datetime").UTC), kind="lead_stale", title="old"))
    await db.commit()
    from app.services import crm
    sent = []

    async def fake_publish(channel, payload):
        sent.append(channel)

    import app.services.realtime as rt
    orig = rt.publish
    rt.publish = fake_publish
    try:
        await crm.alert(db, adm.id, "inbox", "Новое сообщение")
        await crm.alert(db, u.id, "inbox", "Новое сообщение")
    finally:
        rt.publish = orig
    assert sent == [f"user:{u.id}"]
    d = (await client.get("/api/notifications", headers=await login(client, adm.phone))).json()
    assert len(d["items"]) == 4


async def test_final_bonus_from_60_percent(db, client, owner_h):
    """Owner 17.12.2026: a good final (from 60 of 100) → 1000 tg to the teacher; 59 → nothing."""
    from sqlalchemy import select

    from app.models import Accrual
    from tests.test_security import _world

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    t = (await client.post("/api/tests", headers=owner_h, json={"kind": "final", "title": "Final 100", "level_id": g["level_id"],
                                                                 "max_score": 100, "is_published": True})).json()
    for st, score in ((b, 59), (a, 60)):
        r = await client.post(f"/api/tests/{t['id']}/results", headers=owner_h, json={"student_id": st["id"], "manual_score": score})
        await client.put(f"/api/attempts/{r.json()['id']}/review", headers=owner_h, json={"manual_score": score})
    rows = list(await db.scalars(select(Accrual).where(Accrual.kind == "final_test", Accrual.user_id == teacher.id)))
    assert len(rows) == 1 and rows[0].amount == 1000 and ", 60/100" in rows[0].description


async def test_earn_calendar(db, client, owner_h):
    """Owner 17.12.2026: «Мой заработок» — each day's sum and its lines; salary spread over the worked days."""
    from datetime import date

    from app.models import Accrual, StaffDay
    from tests.conftest import branch_id

    y = await branch_id(db, "Янги шахар")
    u = await make_staff(db, "sales", ["Янги шахар"], "+77090003005", "Менеджер")
    other = await make_staff(db, "sales", ["Янги шахар"], "+77090003006", "Другой")
    for dd in (1, 2):
        db.add(StaffDay(user_id=u.id, branch_id=y, day=date(2026, 12, dd), status="work"))
    db.add(Accrual(user_id=u.id, branch_id=y, period="2026-12", kind="salary", amount=10001, ref_type="salary", ref_id=202612,
                   description="Оклад за 12.2026: 2 из 25 дн."))
    db.add(Accrual(user_id=u.id, branch_id=y, period="2026-12", kind="trial_visit", amount=2000, ref_type="lead", ref_id=999999,
                   day=date(2026, 12, 2), description="Пришёл на пробный: Тест"))
    db.add(Accrual(user_id=u.id, branch_id=y, period="2026-12", kind="late_fine", amount=-500, day=date(2026, 12, 2), description="Опоздание"))
    await db.commit()
    h = await login(client, u.phone)
    d = (await client.get("/api/payroll/calendar?period=2026-12", headers=h)).json()
    days = {x["day"]: x for x in d["days"]}
    assert days["2026-12-01"]["total"] == 5000 and days["2026-12-02"]["total"] == 5001 + 2000 - 500
    assert [i["group"] for i in days["2026-12-02"]["items"]] == ["salary", "bonus", "fine"]
    assert d["totals"]["total"] == 11501 and d["totals"]["bonus"] == 2000 and d["totals"]["fine"] == -500
    assert d["totals"]["best_day"] == "2026-12-02"
    # someone else's: the owner yes, a colleague no
    assert (await client.get(f"/api/payroll/calendar?period=2026-12&user_id={u.id}", headers=owner_h)).json()["totals"]["total"] == 11501
    r = await client.get(f"/api/payroll/calendar?period=2026-12&user_id={u.id}", headers=await login(client, other.phone))
    assert r.status_code == 404


async def test_absence_student_tasks(db, client, owner_h):
    """Owner 17.12.2026: «Пропуски больше 3» → the student's tasks with the reason, only for the admin's branch."""
    from app.models import Task, TaskComment
    from tests.test_security import _world

    _, teacher, g, (a, _) = await _world(db, client, owner_h)
    t = Task(title="Пропускал урок: 3 раза", creator_id=teacher.id, link_type="student", link_id=a["id"], auto_kind="absence2", status="done")
    db.add(t)
    await db.flush()
    db.add(TaskComment(task_id=t.id, author_id=teacher.id, at=__import__("app.services.clock", fromlist=["now"]).now(), text="Результат: болел"))
    await db.commit()
    d = (await client.get(f"/api/branch-dashboard/students/{a['id']}/absences", headers=owner_h)).json()
    assert d["tasks"][0]["reason"] == "болел" and d["tasks"][0]["absence"] and d["misses"] == []
    other = await make_staff(db, "branch_admin", ["Север"], "+77090003007", "Админ Север")
    await db.commit()
    r = await client.get(f"/api/branch-dashboard/students/{a['id']}/absences", headers=await login(client, other.phone))
    assert r.status_code == 404  # the student is in Янги шахар
