"""Owner, 07.12.2026: «Доступ для Claude» — a key with which the owner's AI assistant reads the programme, read only."""
from sqlalchemy import select

from app.models import AuditLog
from tests.conftest import login
from tests.test_core_learning import _setup, _student


async def _rpc(client, path, method, params=None, rid=1):
    r = await client.post(path, json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_owner_makes_a_key_and_the_assistant_reads_with_it(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Клод Ученик", "+77054070701")
    th = await login(client, teacher.phone)
    assert (await client.post("/api/ai-access", headers=th, json={})).status_code == 403  # the owner only
    assert (await client.get("/api/ai-access", headers=th)).status_code == 403
    r = await client.post("/api/ai-access", headers=owner_h, json={"name": "Claude владельца"})
    assert r.status_code == 201, r.text
    path = r.json()["path"]
    assert path.startswith("/api/mcp/") and len(path) > 40

    init = await _rpc(client, path, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert init["result"]["protocolVersion"] == "2025-06-18" and "tools" in init["result"]["capabilities"]
    assert (await client.post(path, json={"jsonrpc": "2.0", "method": "notifications/initialized"})).status_code == 202
    tools = (await _rpc(client, path, "tools/list"))["result"]["tools"]
    assert [t["name"] for t in tools] == ["school_sections", "school_read", "school_create_task", "school_create_review", "school_edit"]
    sections = (await _rpc(client, path, "tools/call", {"name": "school_sections", "arguments": {}}))["result"]["content"][0]["text"]
    assert "/students" in sections and "/payments" in sections and "xlsx" not in sections and "/auth" not in sections

    got = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {"path": f"/students/{s['id']}"}}))["result"]
    assert got["isError"] is False and "Клод Ученик" in got["content"][0]["text"] and "+77054070701" in got["content"][0]["text"]
    got = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {"path": "/students", "params": {"q": "Клод"}}}))["result"]
    assert got["isError"] is False and "Клод Ученик" in got["content"][0]["text"]
    # closed: logins and sessions, settings, files, Excel, anything outside the list
    for bad in ("/auth/me", "/security/sessions", "/settings", "/files/abc", "/students/export.xlsx", "/../auth/me", "/chats"):
        res = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {"path": bad}}))["result"]
        assert res["isError"] is True, bad
    # every reading is in the journal
    notes = list(await db.scalars(select(AuditLog.note).where(AuditLog.action == "ai.read")))
    assert f"/students/{s['id']}" in notes and "/students?q" in notes

    # the key itself opens nothing else: it is not a login token, and only POST is served
    assert (await client.get("/api/students", headers={"Authorization": f"Bearer {path.rsplit('/', 1)[1]}"})).status_code == 401
    assert (await client.get(path)).status_code == 405
    assert (await client.post("/api/mcp/" + "x" * 43, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})).status_code == 404

    items = (await client.get("/api/ai-access", headers=owner_h)).json()["items"]
    assert items[0]["active"] is True and items[0]["calls"] >= 5 and "path" not in items[0]
    assert (await client.delete(f"/api/ai-access/{items[0]['id']}", headers=owner_h)).status_code == 204
    assert (await client.post(path, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})).status_code == 404
    assert (await client.get("/api/ai-access", headers=owner_h)).json()["items"][0]["active"] is False


async def test_ending_the_keys_session_closes_the_key(client, db, owner_h):
    path = (await client.post("/api/ai-access", headers=owner_h, json={})).json()["path"]
    assert (await _rpc(client, path, "ping"))["result"] == {}
    sessions = (await client.get("/api/security/sessions", headers=owner_h)).json()
    mine = next(x for x in sessions if (x["user_agent"] or "").startswith("Доступ для Claude"))
    assert (await client.delete(f"/api/security/sessions/{mine['id']}", headers=owner_h)).status_code == 204
    assert (await client.post(path, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})).status_code == 404
