"""Owner, 21.12.2026: brothers and sisters without phones get the mother's number in «Телефон»: no error, one family cabinet."""
from sqlalchemy import select

from app.models import Student, StudentGuardian, User
from app.models.identity import UserKind
from tests.conftest import branch_id

MOM = "+77017771122"


async def test_siblings_share_mothers_number(db, client, owner_h):
    bid = await branch_id(db, "Янги шахар")
    r1 = await client.post("/api/students", headers=owner_h, json={"full_name": "Сериков Али", "phone": MOM, "branch_id": bid,
                                                                    "birth_date": "2015-03-04", "create_account": True})
    assert r1.status_code == 201
    r2 = await client.post("/api/students", headers=owner_h, json={"full_name": "Серикова Аяла", "phone": MOM, "branch_id": bid,
                                                                    "birth_date": "2017-05-06", "create_account": True})
    assert r2.status_code == 201, r2.text
    a, b = await db.get(Student, r1.json()["id"]), await db.get(Student, r2.json()["id"])
    await db.refresh(a)
    u = await db.scalar(select(User).where(User.phone == MOM))
    assert u.kind == UserKind.PARENT and b.phone is None and a.user_id is None
    kids = set(await db.scalars(select(StudentGuardian.student_id).where(StudentGuardian.user_id == u.id)))
    assert kids == {a.id, b.id}
    # A third child entered without a phone, the number typed later in the card.
    r3 = await client.post("/api/students", headers=owner_h, json={"full_name": "Сериков Тимур", "branch_id": bid})
    r = await client.patch(f"/api/students/{r3.json()['id']}", headers=owner_h, json={"phone": MOM})
    assert r.status_code == 200, r.text
    assert len(set(await db.scalars(select(StudentGuardian.student_id).where(StudentGuardian.user_id == u.id)))) == 3
    # The parent signs in with the number and any child's birth date.
    r = await client.post("/api/auth/portal/login", json={"phone": MOM, "password": "06.05.2017"})
    assert r.status_code == 200


async def test_phone_to_parent_button_and_job(db, client, owner_h):
    from app.services import portal_accounts

    bid = await branch_id(db, "Янги шахар")
    r = await client.post("/api/students", headers=owner_h, json={"full_name": "Касымов Арман", "phone": "+77017773344", "branch_id": bid,
                                                                   "birth_date": "2010-01-01", "create_account": True})
    sid = r.json()["id"]
    r = await client.post(f"/api/students/{sid}/phone-to-parent", headers=owner_h, json={"relation": "Мама"})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] is None and r.json()["guardians"][0]["full_name"] == "Мама Касымов"
    assert (await db.scalar(select(User).where(User.phone == "+77017773344"))).kind == UserKind.PARENT

    young = await client.post("/api/students", headers=owner_h, json={"full_name": "Малов Ерасыл", "phone": "+77017773355", "branch_id": bid,
                                                                       "birth_date": "2018-01-01"})
    adult = await client.post("/api/students", headers=owner_h, json={"full_name": "Большов Ерлан", "phone": "+77017773366", "branch_id": bid,
                                                                       "birth_date": "1995-01-01"})
    noted = await client.post("/api/students", headers=owner_h, json={"full_name": "Заметкин Нур", "branch_id": bid,
                                                                       "notes": "Импорт. Контакт: папа +7 701 777 33 77"})
    head = await portal_accounts.parent_phones(db, False)
    assert "из заметок 1, из телефона ученика 1" in head
    await portal_accounts.parent_phones(db, True)
    y, a, n = (await db.get(Student, young.json()["id"]), await db.get(Student, adult.json()["id"]), await db.get(Student, noted.json()["id"]))
    for x in (y, a, n):
        await db.refresh(x)
    assert y.phone is None and a.phone == "+77017773366"
    g = await db.scalar(select(StudentGuardian).where(StudentGuardian.student_id == n.id))
    assert g.relation == "Папа"
