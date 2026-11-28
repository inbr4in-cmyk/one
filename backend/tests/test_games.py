"""Owner's request of 28.11.2026: word games with a few coins a day and a live class quiz."""
from datetime import timedelta

from sqlalchemy import select

from app.models import CoinEntry, GameRound, QuizGame
from app.services.clock import now
from tests.conftest import login
from tests.test_chats import _portal_login, _world


async def _win(client, h, sid, game):
    """Plays a round to a win, reading the answers from the database the way a cheater could not."""
    r = await client.post(f"/api/portal/games/{sid}/rounds", headers=h, json={"game": game})
    assert r.status_code == 201, r.text
    return r.json()


async def test_word_games_check_answers_on_the_server_and_cap_coins(db, client, owner_h):
    _, _, _, (a, b) = await _world(db, client, owner_h)
    sa = await _portal_login(db, client, a["user_id"])
    sb = await _portal_login(db, client, b["user_id"])
    sid = a["id"]
    hub = (await client.get(f"/api/portal/games/{sid}", headers=sa)).json()
    assert hub["earned_today"] == 0 and hub["per_day"] == 5 and hub["reward"]["daily"] == 2 and not hub["daily_done"]
    assert (await client.get(f"/api/portal/games/{sid}", headers=sb)).status_code == 404  # not somebody else's games
    assert (await client.get(f"/api/portal/games/{sid}", headers=owner_h)).status_code == 404

    # «Собери слово»: the answers never leave the server before the word is answered
    v = await _win(client, sa, sid, "scramble")
    assert v["total"] == 10 and all(i["answer"] is None and sorted(i["letters"]) and i["ru"] for i in v["items"])
    g = await db.get(GameRound, v["id"])
    words = [w["en"] for w in g.payload["words"]]
    assert all(sorted(i["letters"]) == sorted(w) for i, w in zip(v["items"], words))
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sb, json={"i": 0, "answer": words[0]})).status_code == 404
    for i, w in enumerate(words):
        r = await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"i": i, "answer": w.upper() if i < 8 else "zzz"})
        assert r.json()["ok"] is (i < 8) and r.json()["items"][i]["answer"] == w
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"i": 0, "answer": words[0]})).status_code == 409
    fin = (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json()
    assert fin["won"] and fin["coins"] == 1 and fin["correct"] == 8 and fin["earned_today"] == 1 and fin["balance"] == 1
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).status_code == 409  # no second coin

    # a lost round gives nothing
    v = await _win(client, sa, sid, "scramble")
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json() == {
        **fin, "won": False, "coins": 0, "correct": 0, "seconds": 0, "answers": [w["en"] for w in (await db.get(GameRound, v["id"])).payload["words"]]}

    # «Найди пару»
    v = await _win(client, sa, sid, "pairs")
    assert len(v["left"]) == len(v["right"]) == 6
    db.expire_all()
    pairs = {w["en"]: w["ru"] for w in (await db.get(GameRound, v["id"])).payload["words"]}
    en = list(pairs)
    wrong = next(ru for ru in v["right"] if ru != pairs[en[0]])
    r = await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"en": en[0], "ru": wrong})
    assert r.json()["ok"] is False and r.json()["mistakes"] == 1
    for e in en:
        assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"en": e, "ru": pairs[e]})).json()["ok"]
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json()["coins"] == 1

    # «Поиск слов»: a word is found by its cells in the grid
    v = await _win(client, sa, sid, "search")
    assert len(v["grid"]) == 7 and all(len(row) == 7 for row in v["grid"]) and len(v["words"]) == 5

    def cells(word):
        for r in range(7):
            for c in range(7):
                for dr, dc in ((0, 1), (1, 0)):
                    at = [(r + dr * k, c + dc * k) for k in range(len(word))]
                    if all(y < 7 and x < 7 and v["grid"][y][x] == ch for (y, x), ch in zip(at, word)):
                        return [list(p) for p in at]

    r = await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"cells": [[0, 0], [1, 1]]})
    assert r.json()["ok"] is False
    for w in v["words"]:
        assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"cells": cells(w)})).json()["ok"], w
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"cells": cells(v["words"][0])})).json()["ok"] is False
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json()["earned_today"] == 3

    # «Слово дня»: one a day, three tries, two coins
    v = await _win(client, sa, sid, "daily")
    assert v["total"] == 1 and v["tries_left"] == 3
    assert (await _win(client, sa, sid, "daily"))["id"] == v["id"]
    db.expire_all()
    word = (await db.get(GameRound, v["id"])).payload["words"][0]["en"]
    r = (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"i": 0, "answer": "nope"})).json()
    assert r["ok"] is False and r["tries_left"] == 2 and r["items"][0]["answer"] is None
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"i": 0, "answer": word})).json()["ok"]
    fin = (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json()
    assert fin["coins"] == 2 and fin["earned_today"] == 5
    assert (await client.get(f"/api/portal/games/{sid}", headers=sa)).json()["daily_done"]

    # the cap of the day: a sixth coin is not given, playing goes on
    v = await _win(client, sa, sid, "pairs")
    db.expire_all()
    for w in (await db.get(GameRound, v["id"])).payload["words"]:
        await client.post(f"/api/portal/games/rounds/{v['id']}/check", headers=sa, json={"en": w["en"], "ru": w["ru"]})
    fin = (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).json()
    assert fin["won"] and fin["coins"] == 0 and fin["earned_today"] == 5 and fin["balance"] == 5
    assert sum(e.delta for e in await db.scalars(select(CoinEntry).where(CoinEntry.student_id == sid, CoinEntry.kind == "game"))) == 5

    # a round left open for long cannot be finished
    v = await _win(client, sa, sid, "pairs")
    db.expire_all()
    (await db.get(GameRound, v["id"])).started_at = now() - timedelta(minutes=31)
    await db.commit()
    assert (await client.post(f"/api/portal/games/rounds/{v['id']}/finish", headers=sa)).status_code == 409


async def test_live_quiz_from_a_ready_set_and_the_teachers_own(db, client, owner_h):
    _, teacher, _, (a, b) = await _world(db, client, owner_h)
    th = await login(client, teacher.phone)
    sa = await _portal_login(db, client, a["user_id"])
    sb = await _portal_login(db, client, b["user_id"])
    assert (await client.get("/api/quizzes", headers=sa)).status_code == 403
    lst = (await client.get("/api/quizzes", headers=th)).json()
    assert lst["items"] == [] and len(lst["ready"]) >= 8 and all(x["count"] == 10 for x in lst["ready"])
    ready = (await client.get("/api/quizzes/ready/to-be", headers=th)).json()
    assert len(ready["questions"]) == 10 and ready["questions"][0]["correct"] == 0

    # the teacher's own quiz
    body = {"title": "Colours", "topic": "Vocabulary", "questions": [
        {"text": "Sky is…", "options": ["blue", "green"], "correct": 0, "seconds": 10},
        {"text": "Grass is…", "options": ["red", "green", "black"], "correct": 1, "seconds": 10}]}
    bad = {**body, "questions": [{"text": "x", "options": ["a", "a"], "correct": 0}]}
    assert (await client.post("/api/quizzes", headers=th, json=bad)).status_code == 400
    qid = (await client.post("/api/quizzes", headers=th, json=body)).json()["id"]
    assert (await client.get(f"/api/quizzes/{qid}", headers=th)).json()["questions"][1]["options"] == ["red", "green", "black"]
    body["questions"][0]["text"] = "The sky is…"
    assert (await client.put(f"/api/quizzes/{qid}", headers=th, json=body)).status_code == 200
    assert (await client.get("/api/quizzes", headers=owner_h)).json()["items"][0]["mine"] is False

    g = (await client.post("/api/quiz-games", headers=th, json={"quiz_id": qid})).json()
    gid, code = g["id"], g["code"]
    assert g["status"] == "lobby" and len(code) == 6 and g["total"] == 2
    assert (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).status_code == 400  # nobody joined yet
    assert (await client.post("/api/portal/quiz/join", headers=sa, json={"student_id": a["id"], "code": "000000"})).status_code == 404
    for h, s in ((sa, a), (sb, b), (sa, a)):
        r = await client.post("/api/portal/quiz/join", headers=h, json={"student_id": s["id"], "code": code})
        assert r.status_code == 200 and r.json()["game_id"] == gid
    assert (await client.post("/api/portal/quiz/join", headers=sb, json={"student_id": a["id"], "code": code})).status_code == 404
    assert len((await client.get(f"/api/quiz-games/{gid}", headers=th)).json()["players"]) == 2
    assert (await client.get(f"/api/portal/quiz/games/{gid}?student_id={a['id']}", headers=sa)).json()["status"] == "lobby"

    st = (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).json()
    assert st["status"] == "question" and st["question"]["correct"] is None and st["counts"] is None
    pa = (await client.get(f"/api/portal/quiz/games/{gid}?student_id={a['id']}", headers=sa)).json()
    assert pa["question"]["text"] == "The sky is…" and pa["question"]["correct"] is None and pa["points"] is None and "top" not in pa
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sa, json={"student_id": a["id"], "choice": 0})).status_code == 200
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sa, json={"student_id": a["id"], "choice": 1})).status_code == 409
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sb, json={"student_id": b["id"], "choice": 3})).status_code == 400
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sb, json={"student_id": b["id"], "choice": 1})).status_code == 200
    st = (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).json()
    assert st["status"] == "reveal" and st["question"]["correct"] == 0 and st["counts"] == [1, 1] and st["answered"] == 2
    assert st["players"][0]["name"] == "Алия" and 500 < st["players"][0]["score"] <= 1000 and st["players"][1]["score"] == 0
    pb = (await client.get(f"/api/portal/quiz/games/{gid}?student_id={b['id']}", headers=sb)).json()
    assert pb["question"]["correct"] == 0 and pb["choice"] == 1 and pb["points"] == 0 and pb["place"] == 2 and pb["top"][0]["name"] == "Алия"
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sb, json={"student_id": b["id"], "choice": 0})).status_code == 409

    # the second question closes by itself when its time is up
    assert (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).json()["q_index"] == 1
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sb, json={"student_id": b["id"], "choice": 1})).status_code == 200
    db.expire_all()
    (await db.get(QuizGame, gid)).q_started_at = now() - timedelta(seconds=11)
    await db.commit()
    assert (await client.post(f"/api/portal/quiz/games/{gid}/answer", headers=sa, json={"student_id": a["id"], "choice": 1})).status_code == 409
    assert (await client.get(f"/api/quiz-games/{gid}", headers=th)).json()["status"] == "reveal"
    st = (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).json()
    assert st["status"] == "finished" and [p["right"] for p in st["players"]] == [1, 1]
    fin = (await client.get(f"/api/portal/quiz/games/{gid}?student_id={a['id']}", headers=sa)).json()
    assert fin["status"] == "finished" and fin["place"] in (1, 2) and len(fin["top"]) == 2
    assert (await client.post(f"/api/quiz-games/{gid}/next", headers=th)).status_code == 409
    assert (await client.post("/api/portal/quiz/join", headers=sa, json={"student_id": a["id"], "code": code})).status_code == 404

    # a ready set is played straight away; another teacher's game is not mine to run
    g2 = (await client.post("/api/quiz-games", headers=th, json={"ready": "past-simple"})).json()
    assert g2["total"] == 10 and g2["title"] == "Past Simple"
    assert (await client.get("/api/quiz-games", headers=th)).json()[0]["id"] == g2["id"]
    # the quiz is removed, the played game stays
    assert (await client.delete(f"/api/quizzes/{qid}", headers=owner_h)).status_code == 204
    assert (await client.get(f"/api/quiz-games/{gid}", headers=th)).json()["status"] == "finished"
