"""Owner, 21.12.2026: a student without his own phone signs in with a login and a password the school gives him."""
from sqlalchemy import select

from app.models import User
from tests.conftest import branch_id, login, make_staff


async def test_login_without_phone(db, client, owner_h):
    bid = await branch_id(db, "Янги шахар")
    r = await client.post("/api/students", headers=owner_h, json={"full_name": "Әлиев Нұрлан", "branch_id": bid, "birth_date": "2014-02-03"})
    sid = r.json()["id"]
    r = await client.post(f"/api/students/{sid}/login", headers=owner_h, json={})
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["login"] == "aliev.n" and len(first["password"]) == 8
    card = (await client.get(f"/api/students/{sid}", headers=owner_h)).json()
    assert card["portal_login"] == "aliev.n" and card["user_id"]

    bad = await client.post("/api/auth/portal/login", json={"phone": "Aliev.N", "password": "wrong-pass"})
    assert bad.status_code == 401
    ok = await client.post("/api/auth/portal/login", json={"phone": " Aliev.N ", "password": first["password"]})
    assert ok.status_code == 200
    me = (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"})).json()
    assert me["kind"] == "student"
    assert (await client.post("/api/auth/portal/login", json={"phone": "nobody.x", "password": "x"})).status_code == 401

    # A new password: the old one stops working. Another student cannot take the login.
    second = (await client.post(f"/api/students/{sid}/login", headers=owner_h, json={})).json()
    assert second["login"] == "aliev.n" and second["password"] != first["password"]
    assert (await client.post("/api/auth/portal/login", json={"phone": "aliev.n", "password": first["password"]})).status_code == 401
    r2 = await client.post("/api/students", headers=owner_h, json={"full_name": "Алиев Нурсултан", "branch_id": bid})
    assert (await client.post(f"/api/students/{r2.json()['id']}/login", headers=owner_h, json={"login": "aliev.n"})).status_code == 409
    r = await client.post(f"/api/students/{r2.json()['id']}/login", headers=owner_h, json={})
    assert r.json()["login"] == "aliev.n2"
    assert (await client.post(f"/api/students/{r2.json()['id']}/login", headers=owner_h, json={"login": "Ал"})).status_code == 400

    # Only who may edit students.
    await make_staff(db, "teacher", ["Янги шахар"], "+77015550931")
    h = await login(client, "+77015550931")
    assert (await client.post(f"/api/students/{sid}/login", headers=h, json={})).status_code == 403
    assert await db.scalar(select(User.phone).where(User.login == "aliev.n")) is None
