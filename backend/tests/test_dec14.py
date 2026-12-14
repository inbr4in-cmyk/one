"""Owner, 14.12.2026: each branch has its Kaspi Pay link; the parent's «Оплатить через Kaspi» opens it."""
from app.models import Branch
from tests.test_chats import _portal_login, _world

PAY = "https://pay.kaspi.kz/pay/dqtkmhws"


async def test_branch_pay_link_is_kaspi_only_and_reaches_the_parent(db, client, owner_h):
    _, _, _, (a, _) = await _world(db, client, owner_h)
    pa = await _portal_login(db, client, a["guardians"][0]["user_id"])
    branch = await db.get(Branch, a["branch_id"])
    bid, name = branch.id, branch.name  # the API commits, so read them now
    assert (await client.get("/api/portal/me", headers=pa)).json()["children"][0]["branch"]["pay_url"] is None

    for bad in ("https://example.com/pay/x", "http://pay.kaspi.kz/pay/x", "https://pay.kaspi.kz.evil.example/pay/x",
                "https://pay.kaspi.kz/", "javascript:alert(1)"):
        r = await client.patch(f"/api/branches/{bid}", headers=owner_h, json={"name": name, "pay_url": bad})
        assert r.status_code == 400, bad
    r = await client.patch(f"/api/branches/{bid}", headers=owner_h, json={"name": name, "pay_url": f"  {PAY} "})
    assert r.status_code == 200 and r.json()["pay_url"] == PAY
    assert (await client.get("/api/portal/me", headers=pa)).json()["children"][0]["branch"]["pay_url"] == PAY

    # a save of the branch card without the field keeps the link; an empty field removes it
    db.expire_all()  # the test shares one session with the API: let the next request read the branch afresh
    r = await client.patch(f"/api/branches/{bid}", headers=owner_h, json={"name": name, "phone": "+77000000001"})
    assert r.json()["pay_url"] == PAY and r.json()["phone"] == "+77000000001"
    db.expire_all()
    r = await client.patch(f"/api/branches/{bid}", headers=owner_h, json={"name": name, "pay_url": ""})
    assert r.json()["pay_url"] is None
