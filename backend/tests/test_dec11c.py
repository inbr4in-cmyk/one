"""Owner, 11.12.2026: one clock for the whole test, the tasks in any order, a way back, a question left for later."""
from datetime import datetime, time, timedelta

from sqlalchemy import select

from app.models import Lesson
from app.services.clock import at_local, today
from tests.test_core_learning import _setup, _student


async def test_staged_test_has_one_clock_and_any_task_can_be_opened_again(client, db, owner_h, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.models import Attempt, Question
    from app.services.test_data import seed_bpt2

    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    tid = (await seed_bpt2(db))["test_id"]
    st = (await client.post(f"/api/tests/{tid}/trial", headers=owner_h)).json()
    aid, end = st["id"], st["stage"]["ends_at"]
    a = await db.get(Attempt, aid)
    assert datetime.fromisoformat(end) - a.part_started_at == timedelta(minutes=75)
    assert st["stage"]["index"] == 0 and len(st["stage"]["nav"]) == st["stage"]["total"] == 12 and st["stage"]["nav"][0] == {
        "index": 0, "section": st["stage"]["section"], "title": st["stage"]["title"], "count": 14, "done": 0}
    keys = {q.id: q for q in await db.scalars(select(Question).where(Question.test_id == tid))}

    async def save(part, answers, **step):
        r = await client.post(f"/api/test-trials/{aid}/save", headers=owner_h, json={"part_id": part, "answers": answers, **step})
        assert r.status_code == 200, r.text
        return r.json()

    # he starts with the second task, leaving the first one empty
    st = await save("g1", {}, goto=1)
    assert st["stage"]["id"] == "g2" and st["stage"]["ends_at"] == end
    g2 = {str(q["id"]): keys[q["id"]].accept[0] for q in st["stage"]["questions"]}
    st = await save("g2", g2, goto=0)
    assert st["stage"]["id"] == "g1" and st["stage"]["nav"][1]["done"] == 9 and st["stage"]["draft"] == {}
    g1 = {str(q["id"]): keys[q["id"]].correct for q in st["stage"]["questions"]}
    first = next(iter(g1))
    # one question is left for later, then he comes back to it; an emptied answer is taken away
    st = await save("g1", {k: v for k, v in g1.items() if k != first}, goto=1)
    assert st["stage"]["nav"][0]["done"] == 13 and len(st["stage"]["draft"]) == 9
    st = await save("g2", {}, goto=0)
    st = await save("g1", {first: g1[first]})
    assert st["stage"]["id"] == "g1" and st["stage"]["nav"][0]["done"] == 14
    wrong = next(k for k in g2)
    st = await save("g2", {wrong: None})  # another task's answers are saved wherever he is
    assert st["stage"]["nav"][1]["done"] == 8
    st = await save("g1", {}, finish=True)
    assert st["stage"] is None and st["attempt"]["status"] == "done" and st["attempt"]["score"] == 14 + 8

    # the time of the whole test runs out: the test closes itself with what is saved
    st = (await client.post(f"/api/tests/{tid}/trial", headers=owner_h)).json()
    aid = st["id"]
    await save("g1", g1, goto=5)
    a = await db.get(Attempt, aid)
    a.part_started_at -= timedelta(minutes=76)
    await db.commit()
    st = (await client.get(f"/api/test-trials/{aid}", headers=owner_h)).json()
    assert st["stage"] is None and st["attempt"]["status"] == "done" and st["attempt"]["score"] == 14


async def test_plain_group_test_is_one_page_of_questions_answered_in_any_order(client, db, owner_h):
    from app.core.security import hash_password
    from app.models import Student, User
    from app.models.identity import UserKind
    from tests.conftest import PASSWORD, login

    bid, teacher, room, g = await _setup(db, client, owner_h)
    gid, lvl = g["id"], g["level_id"]
    test_id = (await client.post("/api/tests", headers=owner_h, json={"kind": "progress", "title": "Progress Test 1", "level_id": lvl, "max_score": 3})).json()["id"]
    for i in range(3):
        await client.post(f"/api/tests/{test_id}/questions", headers=owner_h, json={
            "order": i, "kind": "single", "text": f"Q{i}", "options": ["a", "b", "c"], "correct": [1], "points": 1})
    s = await _student(db, client, owner_h, bid, "Тест Свободный", "+77052227511")
    u = User(kind=UserKind.STUDENT, phone="+77052227521", full_name=s["full_name"], password_hash=hash_password(PASSWORD))
    db.add(u)
    await db.flush()
    (await db.get(Student, s["id"])).user_id = u.id
    await client.post(f"/api/groups/{gid}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": (today() - timedelta(days=5)).isoformat()})
    lesson = Lesson(branch_id=bid, group_id=gid, level_id=lvl, teacher_id=teacher.id, room_id=room.id,
                    starts_at=at_local(today(), time(15, 0)), ends_at=at_local(today(), time(16, 0)))
    db.add(lesson)
    await db.commit()
    h = await login(client, u.phone)
    sid = (await client.post("/api/test-sessions", headers=owner_h, json={"group_id": gid, "test_id": test_id, "lesson_id": lesson.id})).json()["id"]
    board = (await client.post(f"/api/test-sessions/{sid}/start", headers=owner_h, json={"time_limit_min": 40})).json()
    st = (await client.post(f"/api/portal/tests/{sid}/begin", headers=h, json={"student_id": s["id"]})).json()
    sg = st["stage"]
    assert sg["id"] == "all" and sg["total"] == 1 and len(sg["questions"]) == 3 and "correct" not in sg["questions"][0]
    assert datetime.fromisoformat(sg["ends_at"]) == datetime.fromisoformat(board["ends_at"])
    q = [x["id"] for x in sg["questions"]]

    async def save(answers, **step):
        r = await client.post(f"/api/portal/tests/{sid}/save", headers=h, json={"student_id": s["id"], "part_id": "all", "answers": answers, **step})
        assert r.status_code == 200, r.text
        return r.json()

    st = await save({str(q[2]): [1]})  # starts from the last question
    st = await save({str(q[0]): [0]})
    st = await save({str(q[0]): [1]})  # comes back and changes the answer
    assert st["stage"]["nav"][0]["done"] == 2 and st["stage"]["draft"] == {str(q[0]): [1], str(q[2]): [1]}
    st = await save({}, finish=True)
    assert st["stage"] is None and st["attempt"]["status"] == "done" and st["attempt"]["score"] == 2
