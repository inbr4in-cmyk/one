"""Owner, 11.12.2026: word topics inside a homework; the pupil learns them and takes the check once."""
import json
from datetime import timedelta

from sqlalchemy import select

from app.services.clock import today
from tests.test_core_learning import _setup, _student


async def test_words_are_attached_to_homework_and_the_check_is_taken_once(client, db, owner_h, tmp_path):
    from app.core.security import hash_password
    from app.models import CoinEntry, Student, StudentGuardian, User, VocabAttempt, VocabTopic
    from app.models.identity import UserKind
    from app.services import vocab_import
    from tests.conftest import PASSWORD, login

    words = [{"en": f"word{i}", "ipa": f"/w{i}/", "ru": f"слово{i}", "kk": f"сөз{i}"} for i in range(14)]
    f = tmp_path / "v.json"
    f.write_text(json.dumps({"levels": [{"level": "Elementary", "topics": [
        {"num": 1, "title": "Days and numbers", "title_ru": "Дни и числа", "page": 148, "words": words},
        {"num": 2, "title": "Countries", "words": words[:3]}]}]}), encoding="utf-8")
    await vocab_import.run(db, str(f), False)
    assert await db.scalar(select(VocabTopic.id)) is None  # a preview saves nothing
    await vocab_import.run(db, str(f), True)
    await vocab_import.run(db, str(f), True)  # loading again makes no doubles
    topics = (await client.get("/api/vocab/topics", headers=owner_h)).json()
    assert [(t["level"], t["num"], t["count"]) for t in topics] == [("Elementary", 1, 14), ("Elementary", 2, 3)]
    t1, t2 = topics[0]["id"], topics[1]["id"]

    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Слова Арман", "+77052228511")
    u = User(kind=UserKind.STUDENT, phone="+77052228521", full_name=s["full_name"], password_hash=hash_password(PASSWORD))
    p = User(kind=UserKind.PARENT, phone="+77052228531", full_name="Слова Мама", password_hash=hash_password(PASSWORD))
    db.add_all([u, p])
    await db.flush()
    (await db.get(Student, s["id"])).user_id = u.id
    db.add(StudentGuardian(student_id=s["id"], user_id=p.id, relation="mother"))
    await db.commit()
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": (today() - timedelta(days=5)).isoformat()})
    hw = (await client.post(f"/api/groups/{g['id']}/homework", headers=owner_h, json={"title": "Workbook p. 6"})).json()
    r = await client.put(f"/api/homework/{hw['id']}/vocab", headers=owner_h, json={"topic_ids": [t1, t2]})
    assert r.status_code == 200 and [x["id"] for x in r.json()] == [t1, t2], r.text
    assert (await client.put(f"/api/homework/{hw['id']}/vocab", headers=owner_h, json={"topic_ids": [999999]})).status_code == 400
    assert [x["title"] for x in (await client.get(f"/api/groups/{g['id']}/homework", headers=owner_h)).json()[0]["vocab"]] == ["Days and numbers", "Countries"]

    h = await login(client, "+77052228521")
    ph = await login(client, "+77052228531")
    mine = (await client.get(f"/api/portal/students/{s['id']}/homework", headers=h)).json()[0]["vocab"]
    assert mine[0]["count"] == 14 and mine[0]["done"] is False and mine[0]["score"] is None
    base = f"/api/portal/homework/{hw['id']}/vocab/{t1}"
    page = (await client.get(f"/api/portal/students/{s['id']}/homework/{hw['id']}/vocab/{t1}", headers=h)).json()
    assert len(page["words"]) == 14 and page["questions"] == 10 and page["review"] is None
    # a topic that is not in this homework is not given out
    other = (await client.post(f"/api/groups/{g['id']}/homework", headers=owner_h, json={"title": "No words"})).json()
    assert (await client.get(f"/api/portal/students/{s['id']}/homework/{other['id']}/vocab/{t1}", headers=h)).status_code == 404

    assert (await client.post(f"{base}/start", headers=ph, json={"student_id": s["id"]})).status_code == 403  # a parent does not take it
    assert (await client.post(f"{base}/finish", headers=h, json={"student_id": s["id"], "answers": []})).status_code == 400
    qs = (await client.post(f"{base}/start", headers=h, json={"student_id": s["id"]})).json()["questions"]
    assert len(qs) == 10 and {q["kind"] for q in qs} == {"en2tr", "tr2en", "audio"} and all("right" not in q for q in qs)
    assert all("ru" not in q and "en" not in q for q in qs if q["kind"] == "audio")
    assert (await client.post(f"{base}/start", headers=h, json={"student_id": s["id"]})).json()["questions"] == qs  # the same draw
    a = await db.scalar(select(VocabAttempt).where(VocabAttempt.student_id == s["id"]))
    answers = [q["right"] for q in a.questions]
    answers[0] = (answers[0] + 1) % 4
    answers[1] = None
    r = await client.post(f"{base}/finish", headers=h, json={"student_id": s["id"], "answers": answers})
    assert r.status_code == 200 and r.json()["score"] == 8 and r.json()["total"] == 10 and r.json()["coins"] is False, r.text
    assert [x["ok"] for x in r.json()["review"]][:3] == [False, False, True]
    # no coins for words for now (owner, 11.12.2026): the amount is a setting, 0 by default
    assert (await db.scalar(select(CoinEntry.id).where(CoinEntry.student_id == s["id"], CoinEntry.kind == "vocab"))) is None
    # once only
    assert (await client.post(f"{base}/start", headers=h, json={"student_id": s["id"]})).status_code == 409
    assert (await client.post(f"{base}/finish", headers=h, json={"student_id": s["id"], "answers": answers})).status_code == 409
    page = (await client.get(f"/api/portal/students/{s['id']}/homework/{hw['id']}/vocab/{t1}", headers=ph)).json()  # the parent sees the result
    assert page["done"] is True and page["score"] == 8 and len(page["review"]) == 10

    res = (await client.get(f"/api/homework/{hw['id']}/vocab-results", headers=owner_h)).json()
    row = next(x for x in res["students"] if x["student_id"] == s["id"])
    assert row["scores"][str(t1)]["score"] == 8 and row["scores"][str(t2)] is None
    # a topic with a passed check stays in the homework; an untouched one can be taken away
    assert (await client.put(f"/api/homework/{hw['id']}/vocab", headers=owner_h, json={"topic_ids": [t2]})).status_code == 409
    assert [x["id"] for x in (await client.put(f"/api/homework/{hw['id']}/vocab", headers=owner_h, json={"topic_ids": [t1]})).json()] == [t1]
