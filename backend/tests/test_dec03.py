"""Owner, 03.12.2026: the teacher is fined 500 for a student who left the school for good."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Accrual, GroupMember
from app.services import retention
from app.services.clock import period_of, today
from tests.test_core_learning import _setup, _student


async def test_teacher_is_fined_for_a_student_who_left_and_the_month_is_counted_again(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    tid, gid, tname = teacher.id, g["id"], teacher.full_name
    sids = []
    for k in range(3):
        s = await _student(db, client, owner_h, bid, f"Штраф Ученик {k}", f"+7705303{k}3300")
        r = await client.post(f"/api/groups/{gid}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": (today() - timedelta(days=20)).isoformat()})
        assert r.status_code in (200, 201), r.text
        sids.append(s["id"])
    fines = lambda: db.scalars(select(Accrual).where(Accrual.kind == retention.LEFT_FINE, Accrual.user_id == tid).order_by(Accrual.id))  # noqa: E731
    r = await client.patch(f"/api/students/{sids[0]}", headers=owner_h, json={"status": "left", "leave_reason": "переехал"})
    assert r.status_code == 200 and r.json()["status"] == "left", r.text
    got = list(await fines())
    assert len(got) == 1 and got[0].amount == -500 and got[0].period == period_of(today()) and "Штраф Ученик 0" in got[0].description
    # shown as «Штраф» in the salary
    me = (await client.get(f"/api/payroll/person?user_id={tid}&period={period_of(today())}", headers=owner_h)).json()
    assert any(o["title"] == "Штраф: ученик ушёл" and o["amount"] == -500 for o in me["other"])
    # the student stays after all: the fine is taken back
    r = await client.post(f"/api/students/{sids[0]}/leave-decision", headers=owner_h, json={"left": False, "reason": "передумал"})
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    db.expire_all()
    assert list(await fines()) == []
    # a past month counted again: students marked «ушёл» before the rule
    for sid in sids[1:]:
        assert (await client.patch(f"/api/students/{sid}", headers=owner_h, json={"status": "left", "leave_reason": "дорого"})).status_code == 200
    for a in list(await fines()):
        await db.delete(a)
    await db.commit()
    out = await retention.left_fines(db, period_of(today()), False)
    assert out["fines"] == 2 and out["total"] == -1000 and out["by_teacher"] == {tname: 2} and not out["applied"]
    db.expire_all()
    assert list(await fines()) == []
    out = await retention.left_fines(db, period_of(today()), True)
    assert out["applied"] and len(list(await fines())) == 2
    out = await retention.left_fines(db, period_of(today()), True)  # repeated: nothing is doubled
    assert out["fines"] == 0 and out["total"] == -1000 and len(list(await fines())) == 2
    # a move to another branch closes the groups too, but it is not a leave: no fine
    assert await db.scalar(select(GroupMember.id).where(GroupMember.student_id == sids[0], GroupMember.left_on.is_(None))) is not None


async def test_dashboard_day_follows_that_days_leads_and_month_counts_events(client, db, owner_h):
    """Owner, 03.12.2026: a day's CRM tiles show the way of the leads that came that day; a month works as before."""
    from datetime import timedelta

    from app.models import Lead
    from app.services import crm as crm_svc
    from app.services.clock import now, today
    from tests.conftest import branch_id

    bid = await branch_id(db, "Север")
    day = f"/api/dashboard/day?day={today()}"
    month = f"/api/dashboard/day?month={today():%Y-%m}"
    d0 = (await client.get(day, headers=owner_h)).json()["leads"]
    m0 = (await client.get(month, headers=owner_h)).json()["leads"]
    ids = []
    for i in range(3):
        r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": f"Лид Когорта {i}", "phone": f"+7707555770{i}",
                                                                   "source": "walk_in", "branch_id": bid})
        ids.append(r.json()["id"])
    old = await db.get(Lead, ids[2])  # came the day before yesterday, refused today
    old.created_at = now() - timedelta(days=2)
    await db.commit()
    lost = await crm_svc.stage_by_code(db, "main", "lost")
    contacted = await crm_svc.stage_by_code(db, "main", "contacted")
    for lid, st, extra in ((ids[0], contacted, {}), (ids[1], lost, {"lost_kind": "expensive", "lost_reason": "Дорого"}),
                           (ids[2], lost, {"lost_kind": "expensive", "lost_reason": "Дорого"})):
        r = await client.post(f"/api/crm/leads/{lid}/stage", headers=owner_h, json={"stage_id": st.id, **extra})
        assert r.status_code == 200
    d1 = (await client.get(day, headers=owner_h)).json()["leads"]
    assert d1["new"]["count"] == d0["new"]["count"] + 2
    assert d1["contacted"]["count"] == d0["contacted"]["count"] + 1
    assert d1["lost"]["count"] == d0["lost"]["count"] + 1  # the old lead's refusal is not this day's story
    assert ids[2] not in [x["id"] for x in d1["lost"]["items"]]
    m1 = (await client.get(month, headers=owner_h)).json()["leads"]
    assert m1["lost"]["count"] == m0["lost"]["count"] + 2  # the month counts every refusal of the month
    # the lead's own day shows what became of it later
    past = (await client.get(f"/api/dashboard/day?day={today() - timedelta(days=2)}", headers=owner_h)).json()["leads"]
    assert ids[2] in [x["id"] for x in past["new"]["items"]] and ids[2] in [x["id"] for x in past["lost"]["items"]]


async def test_open_group_test_by_link_name_from_list_key_leave_restore(client, db, owner_h, tmp_path):
    """Owner, 03.12.2026: a test for a group without accounts: the link, the pupil picks his name, his browser holds
    the key; leaving annuls, the teacher restores and the pupil goes on by the same link."""
    from datetime import timedelta

    from app.models import Attempt
    from app.services.clock import today
    from tests.test_nov25 import _setup, _student

    bid, teacher, room, g = await _setup(db, client, owner_h)
    gid, lvl = g["id"], g["level_id"]
    test_id = (await client.post("/api/tests", headers=owner_h, json={"kind": "progress", "title": "Progress Test 9", "level_id": lvl, "max_score": 3})).json()["id"]
    for i in range(3):
        await client.post(f"/api/tests/{test_id}/questions", headers=owner_h, json={
            "order": i, "kind": "single", "text": f"Q{i}", "options": ["a", "b", "c"], "correct": [1], "points": 1})
    sids = []
    for i, phone in enumerate(("+77052228411", "+77052228412")):
        s = await _student(db, client, owner_h, bid, f"Открытый Ученик {i}", phone)
        await client.post(f"/api/groups/{gid}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": (today() - timedelta(days=5)).isoformat()})
        sids.append(s["id"])
    r = await client.post("/api/test-sessions", headers=owner_h, json={"group_id": gid, "test_id": test_id})
    assert r.status_code == 201, r.text
    sid, token = r.json()["id"], r.json()["token"]
    assert len(token) >= 20 and r.json()["lesson_id"] is None
    assert (await client.post("/api/test-sessions", headers=owner_h, json={"group_id": gid, "test_id": test_id})).status_code == 409
    url = f"/api/public/group-tests/{token}"
    assert (await client.get("/api/public/group-tests/" + "x" * 24)).status_code == 404
    page = (await client.get(url)).json()
    assert page["status"] == "planned" and [x["id"] for x in page["students"]] == sids and "phone" not in page["students"][0]
    assert (await client.post(f"{url}/begin", json={"student_id": sids[0]})).status_code == 409  # the teacher has not started it
    await client.post(f"/api/test-sessions/{sid}/start", headers=owner_h, json={"time_limit_min": 40})
    r = await client.post(f"{url}/begin", json={"student_id": sids[0]})
    assert r.status_code == 200, r.text
    key, st = r.json()["key"], r.json()["state"]
    assert st["attempt"]["status"] == "in_progress" and "correct" not in st["question"]
    a = await db.scalar(__import__("sqlalchemy").select(Attempt).where(Attempt.session_id == sid, Attempt.student_id == sids[0]))
    assert a.access_key and a.access_key != key  # only the hash is kept
    # the name is taken: another phone cannot go on under it, nor read or answer without the key
    assert (await client.post(f"{url}/begin", json={"student_id": sids[0]})).status_code == 409
    assert (await client.post(f"{url}/state", json={"student_id": sids[0], "key": "x" * 32})).status_code == 403
    assert (await client.post(f"{url}/answer", json={"student_id": sids[0], "key": "x" * 32, "question_id": st["question"]["id"], "answer": [1]})).status_code == 403
    assert (await client.post(f"{url}/state", json={"student_id": sids[1], "key": key})).status_code == 403
    me = {"student_id": sids[0], "key": key}
    assert (await client.post(f"{url}/begin", json=me)).json()["key"] == key  # the same browser comes back
    st = (await client.post(f"{url}/answer", json={**me, "question_id": st["question"]["id"], "answer": [1]})).json()
    assert st["attempt"]["position"] == 1
    st = (await client.post(f"{url}/leave", json=me)).json()
    assert st["attempt"]["status"] == "void" and st["question"] is None
    assert (await client.get(url)).json()["students"][0]["status"] == "void"
    assert (await client.post(f"/api/test-sessions/{sid}/restore", headers=owner_h, json={"student_id": sids[0]})).status_code == 200
    assert (await client.post(f"{url}/state", json=me)).status_code == 403  # restored: the old key is gone
    r = await client.post(f"{url}/begin", json={"student_id": sids[0]})  # the pupil picks his name again and goes on
    key2, st = r.json()["key"], r.json()["state"]
    assert key2 != key and st["attempt"]["status"] == "in_progress" and st["attempt"]["position"] == 1
    me = {"student_id": sids[0], "key": key2}
    for _ in range(2):
        st = (await client.post(f"{url}/answer", json={**me, "question_id": st["question"]["id"], "answer": [1]})).json()
    assert st["attempt"]["status"] == "done" and st["attempt"]["score"] == 3
    assert (await client.post(f"{url}/begin", json={"student_id": sids[0]})).status_code == 409  # taken once
    # the result is in the pupil's card
    mine = (await client.get(f"/api/students/{sids[0]}/tests", headers=owner_h)).json()
    assert any(x["score"] == 3 for x in mine)
    board = (await client.post(f"/api/test-sessions/{sid}/finish", headers=owner_h)).json()
    assert board["status"] == "finished" and (await client.get(url)).json()["status"] == "finished"


async def test_tests_are_loaded_from_files_with_a_preview(client, db, owner_h, tmp_path, monkeypatch):
    import json

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.models import Level, Question, Test
    from app.services import test_import

    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "st"))
    level_id, level_name = (await db.execute(select(Level.id, Level.name).where(Level.archived_at.is_(None)).limit(1))).one()
    doc = {"level": level_name.upper(), "kind": "final", "title": "Final Test Import", "parts": [
        {"id": "g1", "section": "Grammar", "title": "Choose", "minutes": 5, "questions": [
            {"kind": "single", "text": "I ___ a student.", "options": ["am", "is"], "correct": [0]},
            {"kind": "input", "text": "She ___ (be) a teacher.", "accept": ["is", "'s"], "points": 2}]},
        {"id": "l1", "section": "Listening", "title": "Listen", "minutes": 3, "audio": "imp-l1.mp3", "questions": [
            {"kind": "single", "text": "True?", "options": ["True", "False"], "correct": [1]}]},
        {"id": "w1", "section": "Writing", "title": "Write", "minutes": 8, "questions": [{"kind": "text", "text": "About you", "points": 4}]}]}
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "a.json").write_text(json.dumps(doc), encoding="utf-8")
    (folder / "b.json").write_text(json.dumps({**doc, "title": "Broken", "parts": [{"id": "g1", "minutes": 5, "questions": [
        {"kind": "single", "text": "x", "options": ["a", "b"], "correct": [2]}]}]}), encoding="utf-8")
    out = await test_import.run(db, str(folder), False)
    assert out["loaded"] == [] and len(out["errors"]) == 2 and "audio file imp-l1.mp3 not found" in out["errors"][0]["problems"][0]
    (folder / "imp-l1.mp3").write_bytes(b"ID3demo")
    out = await test_import.run(db, str(folder), False)
    assert out["applied"] is False and out["loaded"][0]["questions"] == 4 and out["loaded"][0]["points"] == 8 and out["loaded"][0]["by_hand"] == 1
    assert "correct" in out["errors"][0]["problems"][0]
    assert await db.scalar(select(Test.id).where(Test.title == f"{level_name} Final Test")) is None  # a preview saves nothing
    out = await test_import.run(db, str(folder), True)
    t = await db.scalar(select(Test).where(Test.title == f"{level_name} Final Test", Test.archived_at.is_(None)))
    assert t.level_id == level_id and t.max_score == 8 and t.time_limit_min == 16 and t.parts[1]["audio"] == "/api/test-media/imp-l1.mp3"
    assert len(list(await db.scalars(select(Question).where(Question.test_id == t.id)))) == 4
    r = await client.get("/api/test-media/imp-l1.mp3")
    assert r.status_code == 200 and r.content == b"ID3demo"
    assert (await client.get("/api/test-media/..%2Fenv")).status_code == 404
    # loading again replaces a test nobody has taken, and leaves one a group already uses
    out = await test_import.run(db, str(folder), True)
    assert out["loaded"][0]["replaced"] is True
    assert len(list(await db.scalars(select(Test).where(Test.title == f"{level_name} Final Test", Test.archived_at.is_(None))))) == 1


async def test_materials_folders_upload_in_pieces_view_and_delete(client, db, owner_h, tmp_path, monkeypatch):
    """Owner, 03.12.2026: «Материалы» like a computer: folders, upload by any staff member, watched on the site."""
    from app.core.config import get_settings
    from app.modules import library
    from tests.conftest import login, make_staff

    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    monkeypatch.setattr(library, "PIECE", 8)
    teacher = await make_staff(db, "teacher", ["Север"], "+77053330001", "Учитель Материалов")
    th = await login(client, teacher.phone)
    assert (await client.get("/api/library")).status_code == 401
    top = (await client.post("/api/library/folders", headers=owner_h, json={"name": "Beginner"})).json()
    sub = (await client.post("/api/library/folders", headers=th, json={"parent_id": top["id"], "name": "Audio / Unit 1"})).json()
    assert sub["name"] == "Audio Unit 1"
    again = (await client.post("/api/library/folders", headers=th, json={"parent_id": top["id"], "name": "audio unit 1"})).json()
    assert again["id"] == sub["id"]  # the same folder, not a twin
    # a teacher uploads an mp3 in pieces
    data = b"ID3" + bytes(range(40))
    assert (await client.post("/api/library/uploads", headers=th, json={"folder_id": sub["id"], "name": "virus.exe", "size": 10})).status_code == 400
    up = (await client.post("/api/library/uploads", headers=th, json={"folder_id": sub["id"], "name": "Track 01.MP3", "size": len(data)})).json()
    url = f"/api/library/uploads/{up['id']}"
    r = await client.put(f"{url}?offset=0", headers=th, files={"file": ("p", data[:20])})
    assert r.json() == {"received": 20, "ready": False}
    assert (await client.put(f"{url}?offset=0", headers=th, files={"file": ("p", data[:20])})).json()["received"] == 20  # a repeat adds nothing
    assert (await client.put(f"{url}?offset=20", headers=owner_h, files={"file": ("p", data[20:])})).status_code == 404  # only who started it
    assert (await client.get(f"/api/library?folder_id={sub['id']}", headers=th)).json()["files"] == []  # not shown until whole
    assert (await client.put(f"{url}?offset=20", headers=th, files={"file": ("p", data[20:])})).json() == {"received": len(data), "ready": True}
    # a file whose bytes are not what the name says is refused
    bad = (await client.post("/api/library/uploads", headers=th, json={"folder_id": sub["id"], "name": "film.mp4", "size": 6})).json()
    assert (await client.put(f"/api/library/uploads/{bad['id']}?offset=0", headers=th, files={"file": ("p", b"MZ\x90\x00\x03\x00")})).status_code == 400
    page = (await client.get(f"/api/library?folder_id={sub['id']}", headers=owner_h)).json()
    assert [x["name"] for x in page["path"]] == ["Beginner", "Audio Unit 1"] and len(page["files"]) == 1
    f = page["files"][0]
    assert f["kind"] == "audio" and f["size"] == len(data) and f["by"] == teacher.full_name
    assert (await client.get("/api/library", headers=th)).json()["folders"][0]["items"] == 1
    # listened on the site: a signed link, inline, by ranges; a changed link is refused
    r = await client.get(f["url"], headers={"Range": "bytes=3-6"})
    assert r.status_code == 206 and r.content == data[3:7] and r.headers["content-disposition"].startswith("inline")
    assert (await client.get(f["url"].replace("sig=", "sig=0"))).status_code == 403
    assert (await client.get("/api/library?q=track", headers=th)).json()["files"][0]["id"] == f["id"]
    # another teacher cannot rename or delete it; the uploader and the admin can
    other = await make_staff(db, "teacher", ["Север"], "+77053330002", "Другой Учитель")
    oh = await login(client, other.phone)
    assert (await client.delete(f"/api/library/files/{f['id']}", headers=oh)).status_code == 403
    assert (await client.patch(f"/api/library/files/{f['id']}", headers=th, json={"name": "Unit 1 dialogue"})).json()["name"] == "Unit 1 dialogue.mp3"
    assert (await client.delete(f"/api/library/folders/{sub['id']}", headers=owner_h)).status_code == 409  # not empty
    assert (await client.delete(f"/api/library/files/{f['id']}", headers=owner_h)).status_code == 204
    assert (await client.get(f["url"])).status_code == 404
    assert (await client.delete(f"/api/library/folders/{sub['id']}", headers=owner_h)).status_code == 204


async def test_checker_can_give_points_for_a_typed_answer_the_key_refused(client, db, owner_h):
    """Owner's tests, 03.12.2026: a typed answer is compared with the key only; a right answer written another way
    is counted by the person who checks."""
    from sqlalchemy import select

    from app.models import Attempt, Level, Question, Test
    from app.modules.assessment import engine
    from app.services.clock import now

    level_id = await db.scalar(select(Level.id).where(Level.archived_at.is_(None)).limit(1))
    t = Test(kind="progress", title="Typed override", level_id=level_id, max_score=3, scale=[], is_published=True,
             parts=[{"id": "g1", "section": "Grammar", "title": "Type", "minutes": 5}])
    db.add(t)
    await db.flush()
    qs = [Question(test_id=t.id, order=i, part="g1", kind="input", text=f"Q{i}", options=[], correct=[], accept=["is"], points=1 + i) for i in range(2)]
    db.add_all(qs)
    await db.flush()
    a = Attempt(test_id=t.id, user_id=None, trial=True, answers={str(qs[0].id): "is", str(qs[1].id): "'s"}, position=0,
                started_at=now(), part_started_at=now(), status="in_progress", taker_name="Проба")
    db.add(a)
    await db.flush()
    await engine.close(db, a, t, qs, now())
    await db.commit()
    aid, q0, q1 = a.id, str(qs[0].id), str(qs[1].id)
    d = (await client.get(f"/api/attempts/{aid}/detail", headers=owner_h)).json()
    items = d["parts"][0]["items"]
    assert d["score"] == 1 and items[0]["can_mark"] is False and items[1]["can_mark"] is True
    assert (await client.put(f"/api/attempts/{aid}/marks", headers=owner_h, json={"marks": {q0: 1}})).status_code == 400  # the key took it already
    assert (await client.put(f"/api/attempts/{aid}/marks", headers=owner_h, json={"marks": {q1: 3}})).status_code == 400
    d = (await client.put(f"/api/attempts/{aid}/marks", headers=owner_h, json={"marks": {q1: 2}})).json()
    assert d["score"] == 3 and d["parts"][0]["score"] == 3 and d["parts"][0]["items"][1]["mark"] == 2


async def test_store_reviewer_signs_in_with_his_own_code(db, client, monkeypatch):
    """The reviewer's phone has a fixed code, even with WhatsApp connected; other phones are not touched by it."""
    from app import jobs
    from app.core.config import get_settings
    from app.models import Branch, Student, User
    from app.models.identity import UserKind
    from app.services import meta

    db.add(Branch(name="Первый"))
    db.add(User(kind=UserKind.STUDENT, full_name="Настоящий", phone="+77059990022", locale="ru"))
    await db.commit()
    assert "error" in await jobs.review_account(db)
    monkeypatch.setattr(get_settings(), "review_phone", "8 700 000 00 99")
    monkeypatch.setattr(get_settings(), "review_code", "246810")
    out = await jobs.review_account(db)
    assert out["created"] is True
    assert (await jobs.review_account(db))["created"] is False
    st = await db.get(Student, out["student_id"])
    assert st.phone == "+77000000099" and st.user_id

    monkeypatch.setattr(get_settings(), "wa_phone_number_id", "1")
    monkeypatch.setattr(get_settings(), "wa_access_token", "x")
    sent = []

    async def fake_send(*a, **k):
        sent.append(a)
        return meta.SendResult(True)
    monkeypatch.setattr(meta, "wa_send_text", fake_send)
    assert (await client.post("/api/auth/otp/request", json={"phone": "+77000000099"})).status_code == 204
    assert sent == []
    assert (await client.post("/api/auth/otp/verify", json={"phone": "+77000000099", "code": "246810"})).status_code == 200
    assert (await client.post("/api/auth/otp/request", json={"phone": "+77059990022"})).status_code == 204
    assert (await client.post("/api/auth/otp/verify", json={"phone": "+77059990022", "code": "246810"})).status_code == 401

    # a real student's phone is refused
    monkeypatch.setattr(get_settings(), "review_phone", "+77059990022")
    db.add(Student(full_name="Настоящий", phone="+77059990022", branch_id=st.branch_id))
    await db.commit()
    assert "error" in await jobs.review_account(db)
