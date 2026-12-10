"""Owner, 10.12.2026: a student whose card was made without the cabinet account gets one from the card or in bulk."""
from sqlalchemy import select

from app.models import Student, User
from app.services import portal_accounts
from tests.conftest import make_staff
from tests.test_core_learning import _setup, level_id


async def _bare(client, h, db, bid, name, phone):
    r = await client.post("/api/students", headers=h, json={"full_name": name, "phone": phone, "branch_id": bid,
                                                            "level_id": await level_id(db, "ELE"), "create_account": False})
    assert r.status_code == 201, r.text
    assert r.json()["user_id"] is None
    return r.json()["id"]


async def test_account_from_the_card(client, db, owner_h):
    bid, *_ = await _setup(db, client, owner_h)
    sid = await _bare(client, owner_h, db, bid, "Без доступа", "+77075550001")
    r = await client.post(f"/api/students/{sid}/account", headers=owner_h)
    assert r.status_code == 200 and r.json()["user_id"], r.text
    u = await db.get(User, r.json()["user_id"])
    assert u.phone == "+77075550001" and u.kind == "student"
    # a second press changes nothing
    assert (await client.post(f"/api/students/{sid}/account", headers=owner_h)).json()["user_id"] == u.id
    # the code request now stores a code for this phone
    assert (await client.post("/api/auth/otp/request", json={"phone": "+77075550001"})).status_code == 204
    # a staff phone is refused
    staff = await make_staff(db, "teacher", ["Янги шахар"], "+77075550002", "Учитель")
    sid2 = await _bare(client, owner_h, db, bid, "Тёзка учителя", staff.phone)
    assert (await client.post(f"/api/students/{sid2}/account", headers=owner_h)).status_code == 409


async def test_accounts_in_bulk(client, db, owner_h):
    bid, *_ = await _setup(db, client, owner_h)
    a = await _bare(client, owner_h, db, bid, "Первый", "+77075550011")
    staff = await make_staff(db, "teacher", ["Янги шахар"], "+77075550012", "Учитель")
    b = await _bare(client, owner_h, db, bid, "Второй", staff.phone)
    for sid in (a, b):
        (await db.get(Student, sid)).status = "active"
    await db.flush()
    out = await portal_accounts.grant(db, False)
    assert out.startswith("to give: 1, skipped: 1") and "сотрудник" in out
    assert (await db.scalar(select(Student.user_id).where(Student.id == a))) is None
    out = await portal_accounts.grant(db, True)
    assert out.startswith("given: 1, skipped: 1")
    assert (await db.scalar(select(Student.user_id).where(Student.id == a))) is not None
    assert (await portal_accounts.grant(db, False)).startswith("to give: 0")
