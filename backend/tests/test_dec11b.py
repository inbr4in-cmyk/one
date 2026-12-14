"""Owner's ТЗ «План продаж» (08.12.2026): plan by week and branch, norm, CSV import, fact from the CRM."""
from datetime import timedelta

from app.models import Lead
from app.modules.plan import monday
from app.services.clock import now, today
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def test_sales_plan_norm_week_import_and_fact(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77081100051", "План Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77081100052", "План Учитель")
    sh, th = await login(client, sales.phone), await login(client, teacher.phone)
    w = monday(today())
    nxt = w + timedelta(days=7)
    norm = {"branch_id": bid, "valid_from": w.isoformat(), "leads": 84, "trial_booked": 54, "trial_visited": 41, "sales": 22}
    assert (await client.put("/api/plans/norm", headers=sh, json=norm)).status_code == 403  # a manager changes nothing
    assert (await client.put("/api/plans/norm", headers=owner_h, json=norm)).status_code == 200
    assert (await client.put("/api/plans/norm", headers=owner_h, json={**norm, "valid_from": (w - timedelta(days=7)).isoformat()})).status_code == 400
    assert (await client.get("/api/plans", headers=th)).status_code == 403
    span = f"date_from={w}&date_to={nxt + timedelta(days=6)}&branch_id={bid}"
    rows = (await client.get(f"/api/plans?{span}", headers=sh)).json()["weeks"]
    assert [r["plan"]["leads"] for r in rows] == [84, 84] and rows[0]["source"] == "norm" and rows[0]["current"]
    # one week by hand: the other week stays on the norm
    r = await client.patch("/api/plans/week", headers=owner_h, json={"branch_id": bid, "week_start": nxt.isoformat(), "sales": 9, "comment": "праздники"})
    assert r.status_code == 200
    rows = (await client.get(f"/api/plans?{span}", headers=owner_h)).json()["weeks"]
    assert rows[1]["plan"] == {"leads": 84, "trial_booked": 54, "trial_visited": 41, "sales": 9} and rows[1]["source"] == "manual"
    assert rows[0]["plan"]["sales"] == 22
    # the file: a preview first, then the same file saved; a second load changes nothing
    far = w + timedelta(days=28)
    csv = ("week_start,week_end,branch_id,branch,sales_manager,office_manager,leads_plan,trial_booked_plan,trial_visited_plan,sales_plan,students_target\n"
           f"{far},{far + timedelta(days=6)},{bid},Янги шахар,Камила,Ару,58,37,28,15,253\n"
           f"{nxt},{nxt + timedelta(days=6)},{bid},Янги шахар,Камила,Ару,50,32,24,13,263\n")
    files = lambda: {"file": ("plan.csv", csv.encode(), "text/csv")}  # noqa: E731
    assert (await client.post("/api/plans/import", headers=sh, files=files())).status_code == 403
    pre = (await client.post("/api/plans/import", headers=owner_h, files=files())).json()
    assert pre == {"rows": 2, "added": 1, "changed": 1, "same": 0, "errors": [], "saved": False}
    assert (await client.post("/api/plans/import?commit=true", headers=owner_h, files=files())).json()["saved"] is True
    assert (await client.post("/api/plans/import", headers=owner_h, files=files())).json()["same"] == 2
    bad = csv.replace(str(far), str(far + timedelta(days=1)))
    r = (await client.post("/api/plans/import?commit=true", headers=owner_h, files={"file": ("p.csv", bad.encode(), "text/csv")})).json()
    assert r["errors"] and r["saved"] is False
    rows = (await client.get(f"/api/plans?date_from={w}&date_to={far}&branch_id={bid}", headers=owner_h)).json()["weeks"]
    assert rows[1]["plan"]["sales"] == 13 and rows[1]["source"] == "import" and rows[1]["students_target"] == 263
    assert rows[4]["plan"]["leads"] == 58 and rows[4]["fact"] is None  # a week to come has no fact yet
    # the fact of the running week: two leads came, one of them was won
    before = rows[0]["fact"]
    ids = [(await client.post("/api/crm/leads", headers=sh, json={"full_name": f"Плановый {i}", "phone": f"+7701711005{i}", "branch_id": bid})).json()["id"] for i in range(2)]
    pipe = (await client.get("/api/crm/pipelines", headers=owner_h)).json()
    won = next(s for p in pipe for s in p["stages"] if s["is_won"])
    assert (await client.post(f"/api/crm/leads/{ids[0]}/stage", headers=owner_h, json={"stage_id": won["id"]})).status_code == 200
    old = await db.get(Lead, ids[1])
    old.created_at = now() - timedelta(days=30)  # a lead of another week is not this week's
    await db.commit()
    cur = (await client.get(f"/api/plans?{span}", headers=owner_h)).json()["weeks"][0]
    assert cur["fact"]["leads"] == before["leads"] + 1 and cur["fact"]["sales"] == before["sales"] + 1
    assert cur["percent"]["sales"] == round(100 * cur["fact"]["sales"] / 22) and cur["plan_today"]["sales"] <= 22
    tile = (await client.get("/api/plans/tile", headers=owner_h)).json()
    mine = next(x for x in tile if x["branch_id"] == bid)
    assert mine["sales"]["fact"] == cur["fact"]["sales"] and mine["leads"]["plan"] == 84
    m = (await client.get(f"/api/plans/monthly?date_from={w}&date_to={far}&branch_id={bid}", headers=owner_h)).json()
    assert m["total"]["plan"]["sales"] == 22 + 13 + 22 + 22 + 15 and m["total"]["fact"]["sales"] == cur["fact"]["sales"]
    assert any(n["current"] and n["leads"] == 84 for n in (await client.get(f"/api/plans/norm?branch_id={bid}", headers=sh)).json())
    audit = (await client.get("/api/audit?entity=sales_plan", headers=owner_h)).json()
    assert any(x["action"] == "plan.week" for x in (audit["items"] if isinstance(audit, dict) else audit))


async def test_cash_flow_and_turnover_sheet(client, db, owner_h):
    from sqlalchemy import select

    from app.models import ExpenseCategory, Student
    from tests.test_money_work import _pay, _student

    y = await branch_id(db, YANGI)
    before = (await client.get(f"/api/finance/cashflow?branch_id={y}", headers=owner_h)).json()["branches"][0]
    st = await _student(db, client, owner_h, y)
    p = await _pay(client, owner_h, st["id"], 8)
    rent = await db.scalar(select(ExpenseCategory.id).where(ExpenseCategory.code == "rent"))
    d = today().isoformat()
    assert (await client.post("/api/expenses", headers=owner_h, json={"branch_id": y, "category_id": rent, "amount": 5000, "spent_on": d})).status_code == 201
    rep = (await client.get(f"/api/finance/cashflow?branch_id={y}", headers=owner_h)).json()
    row = rep["branches"][0]
    assert row["in"] == before["in"] + p["amount"] and row["in_by_method"]["Kaspi"] >= p["amount"]
    assert row["out"] == before["out"] + 5000 and row["out_by_category"]["Аренда"] >= 5000
    # owner 14.12: lessons and books apart; together they are all the money in
    assert row["in_split"]["pay"] == before["in_split"]["pay"] + p["amount"] and sum(row["in_split"].values()) == row["in"]
    assert sum(rep["total"]["in_split"].values()) == rep["total"]["in"]
    assert row["closing"] == row["opening"] + row["in"] - row["out"] and row["opening"] == before["opening"]
    # tomorrow's opening balance is today's closing one
    nxt = (today() + timedelta(days=1)).isoformat()
    assert (await client.get(f"/api/finance/cashflow?branch_id={y}&date_from={nxt}&date_to={nxt}", headers=owner_h)).json()["branches"][0]["opening"] == row["closing"]
    row_s = await db.get(Student, st["id"])
    row_s.lessons_left -= 10  # held lessons took the balance below zero
    await db.commit()
    tv = (await client.get(f"/api/finance/turnover?branch_id={y}", headers=owner_h)).json()
    assert tv["money"][0]["closing"] == row["closing"] and tv["money"][0]["debit"] == row["in"]
    mine = next(r for r in tv["students"] if r["student_id"] == st["id"])
    assert mine["debit"] == 8 and mine["closing"] == -2 and tv["debtors"] >= 1
    assert all(r["closing"] == r["opening"] + r["debit"] - r["credit"] for r in tv["students"] + tv["staff"] + tv["money"])
    sales = await make_staff(db, "sales", [YANGI], "+77081100061", "Без Финансов")
    assert (await client.get("/api/finance/turnover", headers=await login(client, sales.phone))).status_code == 403
    r = await client.get(f"/api/finance/export/turnover.xlsx?period={d[:7]}", headers=owner_h)
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert (await client.get("/api/finance/export/cashflow.xlsx", headers=owner_h)).status_code == 200


async def test_debtor_gets_a_task_and_it_closes_when_he_pays(client, db, owner_h):
    from sqlalchemy import select

    from app.models import Student, Task
    from app.models.learning import BalanceEntry
    from app.modules.work import debt
    from tests.test_money_work import _pay, _student

    y = await branch_id(db, YANGI)
    admin = await make_staff(db, "branch_admin", [YANGI], "+77081100071", "Админ Долгов")
    teacher = await make_staff(db, "teacher", [YANGI], "+77081100072", "Учитель Долгов")
    ah = await login(client, admin.phone)
    st = await _student(db, client, owner_h, y)
    s = await db.get(Student, st["id"])
    s.lessons_left = -2
    db.add(BalanceEntry(student_id=s.id, at=now() - timedelta(days=1), kind="lesson", lessons_delta=-2, money_delta=0, lesson_price=0,
                        lessons_after=-2, money_after=0))
    await db.commit()
    assert (await debt.control(db))["made"] == 0  # one day in debt: the task comes after three
    from app.models import Setting

    (await db.scalar(select(Setting).where(Setting.key == "debt_task_days"))).value = {"v": 1}  # the school sets after how many days
    await db.commit()
    assert (await debt.control(db))["made"] >= 1
    await db.commit()
    assert (await debt.control(db))["made"] == 0  # no second task while the first is open
    t = await db.scalar(select(Task).where(Task.auto_kind == "debt", Task.link_id == s.id))
    card = (await client.get(f"/api/tasks/{t.id}", headers=ah)).json()
    assert card["kind"] == "debt" and card["debt"]["lessons"] == 2 and card["title"].startswith("Связаться с должником")
    lst = (await client.get(f"/api/debtors?branch_id={y}", headers=ah)).json()
    mine = next(r for r in lst["items"] if r["student_id"] == s.id)
    assert mine["lessons"] == 2 and mine["task_id"] == t.id and mine["days"] >= 1
    assert (await client.get("/api/debtors", headers=await login(client, teacher.phone))).status_code == 403  # a teacher sees no balances
    url = f"/api/tasks/{t.id}/debt-result"
    assert (await client.post(url, headers=ah, json={"result": "promised"})).status_code == 400
    day = (today() + timedelta(days=2)).isoformat()
    r = await client.post(url, headers=ah, json={"result": "promised", "promise_date": day, "text": "Мама оплатит в пятницу"})
    assert r.status_code == 200 and r.json()["debt"]["promise_date"] == day and r.json()["status"] == "in_progress"
    r = await client.post(url, headers=ah, json={"result": "no_answer"})
    assert r.json()["debt"]["tries"] == 1
    await _pay(client, owner_h, s.id, 8)
    out = await debt.control(db)
    await db.commit()
    await db.refresh(t)
    assert out["closed"] >= 1 and t.status == "done"
    assert all(r["student_id"] != s.id for r in (await client.get("/api/debtors", headers=ah)).json()["items"])
