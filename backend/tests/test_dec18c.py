"""Owner, 18.12.2026: a test in two days (Grammar + Vocabulary, then the rest) with one result, a make-up for chosen
students, and a short leave of the page («вылетает») does not annul the test."""
from datetime import timedelta

from app.models import Attempt, Test
from tests.test_core_learning import _setup, _student


async def _world(db, client, owner_h, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.services.test_data import seed_bpt2

    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    bid, teacher, room, g = await _setup(db, client, owner_h)
    tid = (await seed_bpt2(db))["test_id"]
    t = await db.get(Test, tid)
    t.level_id = g["level_id"]
    sids = []
    for i, phone in enumerate(("+77052228411", "+77052228412", "+77052228413")):
        s = await _student(db, client, owner_h, bid, f"Екі Күн {i}", phone)
        await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
        sids.append(s["id"])
    await db.commit()
    return g, tid, sids


async def _plan(client, owner_h, g, tid, **kw):
    r = await client.post("/api/test-sessions", headers=owner_h, json={"group_id": g["id"], "test_id": tid, **kw})
    assert r.status_code == 201, r.text
    ts = r.json()
    assert (await client.post(f"/api/test-sessions/{ts['id']}/start", headers=owner_h, json={"time_limit_min": 60})).status_code == 200
    return ts


async def _begin(client, ts, sid):
    r = await client.post(f"/api/public/group-tests/{ts['token']}/begin", json={"student_id": sid})
    assert r.status_code == 200, r.text
    return {"student_id": sid, "key": r.json()["key"]}, r.json()["state"]


async def test_two_days_one_result_and_make_up(db, client, owner_h, tmp_path, monkeypatch):
    g, tid, sids = await _world(db, client, owner_h, tmp_path, monkeypatch)
    d1 = await _plan(client, owner_h, g, tid, day=1)
    assert d1["day"] == 1 and set(d1["part_ids"]) == {"g1", "g2", "g3", "v1", "v2", "v3"}
    url = f"/api/public/group-tests/{d1['token']}"
    me, st = await _begin(client, d1, sids[0])
    assert st["stage"]["total"] == 6 and [x["section"] for x in st["stage"]["nav"]][-1] == "Vocabulary"
    st = (await client.post(f"{url}/save", json={**me, "part_id": "g1", "answers": {}, "finish": True})).json()
    assert st["attempt"]["status"] == "partial"
    a = await db.get(Attempt, st["attempt"]["id"])
    assert a.finished_at is None and set(a.parts_done) == set(d1["part_ids"])
    # day 2: the same attempt goes on with Reading … Speaking; finishing it ends the whole test
    d2 = await _plan(client, owner_h, g, tid, day=2)
    assert d2["day"] == 2
    me2, st = await _begin(client, d2, sids[0])
    assert st["attempt"]["id"] == a.id and st["stage"]["nav"][0]["section"] == "Reading"
    st = (await client.post(f"/api/public/group-tests/{d2['token']}/save", json={**me2, "part_id": "r1", "answers": {}, "finish": True})).json()
    await db.refresh(a)
    assert a.finished_at is not None and a.status in ("done", "needs_review") and len(a.session_ids) == 2
    # the student who missed day 1 gets a make-up of day 1 alone; nobody else sees it
    up = await _plan(client, owner_h, g, tid, day=1, student_ids=[sids[1]])
    assert up["student_names"] == ["Екі Күн 1"]
    names = (await client.get(f"/api/public/group-tests/{up['token']}")).json()["students"]
    assert [x["id"] for x in names] == [sids[1]]
    assert (await client.post(f"/api/public/group-tests/{up['token']}/begin", json={"student_id": sids[2]})).status_code == 404
    # day 1 again for one who passed it: refused
    up0 = await _plan(client, owner_h, g, tid, day=1, student_ids=[sids[2]])
    assert up0["id"] != up["id"]
    board = (await client.get(f"/api/test-sessions/{d1['id']}", headers=owner_h)).json()
    assert any(r["student_id"] == sids[0] for r in board["rows"])


async def test_short_leave_goes_on_long_one_annuls(db, client, owner_h, tmp_path, monkeypatch):
    from app.modules.assessment import engine

    monkeypatch.setattr(engine, "LEAVE_FREE", 5)
    g, tid, sids = await _world(db, client, owner_h, tmp_path, monkeypatch)
    ts = await _plan(client, owner_h, g, tid)
    url = f"/api/public/group-tests/{ts['token']}"
    me, st = await _begin(client, ts, sids[0])
    st = (await client.post(f"{url}/leave", json=me)).json()
    assert st["attempt"]["status"] == "in_progress"
    st = (await client.post(f"{url}/state", json=me)).json()
    assert st["attempt"]["status"] == "in_progress" and st["attempt"]["leaves"] == 1 and st["stage"] is not None
    # away for two minutes: annulled from the moment he left
    await client.post(f"{url}/leave", json=me)
    a = await db.get(Attempt, st["attempt"]["id"])
    await db.refresh(a)
    a.left_at -= timedelta(minutes=2)
    await db.commit()
    st = (await client.post(f"{url}/state", json=me)).json()
    assert st["attempt"]["status"] == "void"
    board = (await client.get(f"/api/test-sessions/{ts['id']}", headers=owner_h)).json()
    assert next(r for r in board["rows"] if r["student_id"] == sids[0])["leaves"] == 2
