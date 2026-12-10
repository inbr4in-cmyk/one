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


async def test_cabinet_login_by_birth_date(client, db, owner_h):
    from datetime import date

    bid, *_ = await _setup(db, client, owner_h)
    r = await client.post("/api/students", headers=owner_h, json={
        "full_name": "С аккаунтом", "phone": "+77075550021", "branch_id": bid, "level_id": await level_id(db, "ELE"),
        "birth_date": "2001-04-22", "guardians": [{"full_name": "Мама", "phone": "+77075550022", "relation": "мама"}]})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]

    async def go(phone, pw):
        return await client.post("/api/auth/portal/login", json={"phone": phone, "password": pw})

    assert (await go("+77075550021", "22042002")).status_code == 401
    r = await go("+77075550021", "22 04 2001")
    assert r.status_code == 200 and r.json()["access_token"], r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = (await client.get("/api/auth/me", headers=h)).json()
    assert me["kind"] == "student" and me["own_password"] is False
    # the parent signs in with the child's birth date
    assert (await go("+77075550022", "22.04.2001")).status_code == 200
    # a staff phone never opens this way
    staff = await make_staff(db, "teacher", ["Янги шахар"], "+77075550023", "Учитель")
    staff.birth_date = date(2001, 4, 22)
    await db.flush()
    assert (await go(staff.phone, "22042001")).status_code == 401
    # an own password replaces the birth date
    assert (await client.post("/api/auth/password", headers=h, json={"old_password": "22042001", "new_password": "22042001"})).status_code == 400
    assert (await client.post("/api/auth/password", headers=h, json={"old_password": "22042001", "new_password": "kitap77"})).status_code == 204
    assert (await go("+77075550021", "22042001")).status_code == 401
    assert (await go("+77075550021", "kitap77")).status_code == 200
    # the admin resets it back to the birth date
    assert (await client.post(f"/api/students/{sid}/password-reset", headers=owner_h)).status_code == 204
    assert (await go("+77075550021", "22042001")).status_code == 200
    # a card without an account gets it at the first right sign-in
    r = await client.post("/api/students", headers=owner_h, json={"full_name": "Без аккаунта", "phone": "+77075550024", "branch_id": bid,
                                                                  "level_id": await level_id(db, "ELE"), "birth_date": "2010-01-05", "create_account": False})
    assert r.json()["user_id"] is None
    assert (await go("+77075550024", "05012010")).status_code == 200
    assert (await client.get(f"/api/students/{r.json()['id']}", headers=owner_h)).json()["user_id"]
    # five wrong tries close the phone for a while, even for the right date
    for _ in range(5):
        assert (await go("+77075550024", "01012010")).status_code in (401, 429)
    assert (await go("+77075550024", "05012010")).status_code == 429
