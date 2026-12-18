"""Owner, 18.12.2026: «Мои задачи» dashboard for sales; the methodist edits test stages; «Удалить тест»."""
from app.models import Test, TestSession
from tests.test_dec18c import _world


async def test_sales_dashboard_own_tasks(db, client, owner_h):
    me = (await client.get("/api/auth/me", headers=owner_h)).json()
    r = await client.post("/api/tasks", headers=owner_h, json={"title": "Позвонить клиенту", "assignee_ids": [me["id"]]})
    assert r.status_code in (200, 201), r.text
    d = (await client.get("/api/sales-dashboard", headers=owner_h)).json()
    assert any(x["title"] == "Позвонить клиенту" for x in d["lists"]["nodate"]["rows"])


async def test_parts_edit_and_archive(db, client, owner_h, tmp_path, monkeypatch):
    g, tid, sids = await _world(db, client, owner_h, tmp_path, monkeypatch)
    parts = (await client.get(f"/api/tests/{tid}/parts", headers=owner_h)).json()
    body = [{"id": p["id"], "title": p.get("title"), "minutes": p.get("minutes")} for p in parts]
    body[0]["title"] = "Grammar 1 (новое)"
    r = await client.put(f"/api/tests/{tid}/parts", headers=owner_h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()[0]["title"] == "Grammar 1 (новое)"
    assert r.json()[0].get("audio") == parts[0].get("audio")
    bad = await client.put(f"/api/tests/{tid}/parts", headers=owner_h, json=body[1:])
    assert bad.status_code == 400
    r = await client.post("/api/test-sessions", headers=owner_h, json={"group_id": g["id"], "test_id": tid})
    assert r.status_code == 201
    assert (await client.post(f"/api/tests/{tid}/archive", headers=owner_h)).status_code == 204
    t = await db.get(Test, tid)
    await db.refresh(t)
    assert t.archived_at is not None
    assert await db.get(TestSession, r.json()["id"]) is None
