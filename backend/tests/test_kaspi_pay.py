"""Owner, 15.12.2026: whose Kaspi payment came in. Before Kaspi opens the branch admins get a task with who, for whom and
how much; back in the app the person answers «Я оплатил» / «Не оплатил»; the admin takes the payment from the task."""
from sqlalchemy import select

from app.models import Branch, Notification, Task
from tests.test_chats import _portal_login, _world

PAY = "https://pay.kaspi.kz/pay/dqtkmhws"


async def _setup(db, client, owner_h):
    _, _, _, (a, b) = await _world(db, client, owner_h)
    pa = await _portal_login(db, client, a["guardians"][0]["user_id"])
    pb = await _portal_login(db, client, b["guardians"][0]["user_id"])
    return a, b, pa, pb


async def test_no_link_no_kaspi(db, client, owner_h):
    a, _, pa, _ = await _setup(db, client, owner_h)
    r = await client.post(f"/api/portal/students/{a['id']}/kaspi-pay", headers=pa, json={"amount": 30000})
    assert r.status_code == 400 and "не подключена" in r.text


async def test_paid_then_the_admin_takes_the_payment(db, client, owner_h):
    a, b, pa, pb = await _setup(db, client, owner_h)
    (await db.get(Branch, a["branch_id"])).pay_url = PAY
    await db.flush()
    url = f"/api/portal/students/{a['id']}/kaspi-pay"

    r = await client.post(url, headers=pa, json={"amount": 30000})
    assert r.status_code == 201 and r.json()["pay_url"] == PAY
    req = r.json()["request"]
    assert req["state"] == "opened" and req["amount"] == 30000
    # a second tap soon after updates the same task instead of making another
    r = await client.post(url, headers=pa, json={"amount": 35000})
    assert r.json()["request"]["id"] == req["id"] and r.json()["request"]["amount"] == 35000
    assert len((await db.scalars(select(Task).where(Task.auto_kind == "kaspi_payment"))).all()) == 1
    # another family cannot pay for this child nor answer for this payment
    assert (await client.post(url, headers=pb, json={"amount": 100})).status_code == 404
    assert (await client.post(f"/api/portal/kaspi-pay/{req['id']}/answer", headers=pb, json={"paid": True})).status_code == 404

    # the admins see the task as soon as Kaspi opened, before any answer
    task = (await client.get(f"/api/tasks/{req['id']}", headers=owner_h)).json()
    assert task["kind"] == "kaspi" and task["kaspi"]["state"] == "opened" and task["kaspi"]["amount"] == 35000
    assert task["kaspi"]["student"] == a["full_name"] and task["kaspi"]["payer"]

    # back in the app: «Вы оплатили?»
    assert (await client.get(url, headers=pa)).json()["pending"]["id"] == req["id"]
    r = await client.post(f"/api/portal/kaspi-pay/{req['id']}/answer", headers=pa, json={"paid": True})
    assert r.json()["request"]["state"] == "paid"
    assert (await client.get(url, headers=pa)).json()["pending"] is None
    task = (await client.get(f"/api/tasks/{req['id']}", headers=owner_h)).json()
    assert task["priority"] == "high" and task["title"].startswith("Проверьте оплату Kaspi")

    # the admin cannot close it as taken without the payment, nor with another child's payment
    res = f"/api/tasks/{req['id']}/kaspi-result"
    assert (await client.post(res, headers=owner_h, json={"accepted": True})).status_code == 400
    other = (await client.post("/api/payments", headers=owner_h, json={"student_id": b["id"], "amount": 5000, "method": "kaspi"})).json()
    assert (await client.post(res, headers=owner_h, json={"accepted": True, "payment_id": other["id"]})).status_code == 400
    p = (await client.post("/api/payments", headers=owner_h, json={"student_id": a["id"], "amount": 35000, "method": "kaspi"})).json()
    task = (await client.post(res, headers=owner_h, json={"accepted": True, "payment_id": p["id"]})).json()
    assert task["status"] == "done" and task["kaspi"]["payment_id"] == p["id"]
    assert (await client.post(res, headers=owner_h, json={"accepted": True, "payment_id": p["id"]})).status_code == 400
    parent = a["guardians"][0]["user_id"]
    told = (await db.scalars(select(Notification.title).where(Notification.user_id == parent))).all()
    assert "Оплата получена" in told


async def test_not_paid_closes_and_not_found_needs_a_reason(db, client, owner_h):
    a, _, pa, _ = await _setup(db, client, owner_h)
    (await db.get(Branch, a["branch_id"])).pay_url = PAY
    await db.flush()
    url = f"/api/portal/students/{a['id']}/kaspi-pay"
    first = (await client.post(url, headers=pa, json={"amount": 30000})).json()["request"]
    r = await client.post(f"/api/portal/kaspi-pay/{first['id']}/answer", headers=pa, json={"paid": False})
    assert r.json()["request"]["state"] == "not_paid"
    assert (await client.get(f"/api/tasks/{first['id']}", headers=owner_h)).json()["status"] == "cancelled"

    # a new try after «не оплатил» is a new task; «оплата не найдена» needs a reason and is told to the parent
    second = (await client.post(url, headers=pa, json={"amount": 30000})).json()["request"]
    assert second["id"] != first["id"]
    await client.post(f"/api/portal/kaspi-pay/{second['id']}/answer", headers=pa, json={"paid": True})
    res = f"/api/tasks/{second['id']}/kaspi-result"
    assert (await client.post(res, headers=owner_h, json={"accepted": False, "text": "нет"})).status_code == 400
    task = (await client.post(res, headers=owner_h, json={"accepted": False, "text": "В Kaspi нет поступления на эту сумму"})).json()
    assert task["status"] == "done" and task["kaspi"]["state"] == "paid"
    parent = a["guardians"][0]["user_id"]
    told = (await db.scalars(select(Notification.body).where(Notification.user_id == parent))).all()
    assert "В Kaspi нет поступления на эту сумму" in told
