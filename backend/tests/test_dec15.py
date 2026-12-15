"""Owner, 15.12.2026: a former student (left / finished) who came back and paid is a sale of its own:
the return bonus to the return card's manager or the seller, «Вернулись» in the managers report, dashboard and plan."""
from sqlalchemy import select

from app.models import Accrual, Payment, Student
from app.models.learning import StudentStatus
from app.services.clock import now, today
from tests.conftest import branch_id, level_id, login, make_staff
from tests.test_core_learning import _student

YANGI = "Янги шахар"


async def test_returned_student_payment_counts_apart(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    seller = await make_staff(db, "sales", [YANGI], "+77080001501", "Продавец Возврат")
    s = await _student(db, client, owner_h, bid, name="Вернулся Старый", phone="+77051115501")
    f = await _student(db, client, owner_h, bid, name="Закончил Давно", phone="+77051115502")
    new = await _student(db, client, owner_h, bid, name="Новый Ученик", phone="+77051115503")
    for sid, st in ((s["id"], StudentStatus.LEFT), (f["id"], StudentStatus.FINISHED)):
        x = await db.get(Student, sid)
        x.status, x.left_at = st, now()
    await db.commit()
    ele = await level_id(db, "ELE")
    for sid in (s["id"], f["id"], new["id"]):
        r = await client.post("/api/payments", headers=owner_h, json={"student_id": sid, "level_id": ele, "lessons": 12, "method": "cash",
                                                                     "seller_id": seller.id})
        assert r.status_code == 201, r.text
    pays = {p.student_id: p for p in await db.scalars(select(Payment).where(Payment.student_id.in_((s["id"], f["id"], new["id"]))))}
    assert pays[s["id"]].is_return and pays[f["id"]].is_return and not pays[new["id"]].is_return
    assert (await db.get(Student, s["id"])).status == StudentStatus.ACTIVE
    # the bonus goes to the seller (no return card manager) and is tied to the payment, so a refund cancels it
    bonus = list(await db.scalars(select(Accrual).where(Accrual.kind == "return", Accrual.user_id == seller.id)))
    assert {(a.ref_type, a.ref_id) for a in bonus} == {("payment", pays[s["id"]].id), ("payment", pays[f["id"]].id)}
    r = await client.post(f"/api/payments/{pays[s['id']].id}/refund", headers=owner_h, json={"amount": pays[s["id"]].amount, "lessons": 12, "reason": "ошибка"})
    assert r.status_code == 201, r.text
    assert r.json()["bonuses_reversed"] >= 1

    rep = (await client.get(f"/api/reports/managers?date_from={today()}&date_to={today()}", headers=owner_h)).json()
    row = next(x for x in rep["rows"] if x["user_id"] == seller.id)
    assert row["returned"] == 2 and rep["total"]["returned"] >= 2
    day = (await client.get(f"/api/dashboard/day?day={today()}", headers=owner_h)).json()
    names = {x["full_name"] for x in day["returned"]["items"]}
    assert {"Вернулся Старый", "Закончил Давно"} <= names and "Новый Ученик" not in names
    weeks = (await client.get(f"/api/plans?branch_id={bid}&date_from={today()}&date_to={today()}", headers=owner_h)).json()["weeks"]
    assert weeks[0]["fact"]["returned"] >= 2
    months = (await client.get(f"/api/plans/monthly?branch_id={bid}&date_from={today()}&date_to={today()}", headers=owner_h)).json()
    assert months["total"]["fact"]["returned"] >= 2
    # a seller without own leads still sees his return in the report; nothing leaks to a teacher
    teacher = await make_staff(db, "teacher", [YANGI], "+77080001502", "Учитель")
    th = await login(client, teacher.phone)
    assert (await client.get(f"/api/dashboard/day?day={today()}", headers=th)).status_code == 403
