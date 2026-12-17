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
