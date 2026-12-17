"""Certificates after a Final Test (owner's ТЗ, 17.12.2026): from 60 % one certificate per level, PDF with a QR to
the school's site, a public check page without scores, revoked when a re-check drops the score."""
from sqlalchemy import select

from tests.conftest import login, make_staff


def test_latin_name():
    from app.services.certificates import latin
    assert latin("Әлмырза Аружан Ерланқызы") == "Aruzhan Almyrza"
    assert latin("Иванов Пётр") == "Pyotr Ivanov"


async def test_certificate_flow(db, client, owner_h):
    from app.models import Certificate, Level
    from tests.test_security import _world

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    lv = await db.get(Level, g["level_id"])
    lv.cert_code = "A2"
    await db.commit()
    t = (await client.post("/api/tests", headers=owner_h, json={"kind": "final", "title": "Final 100", "level_id": g["level_id"],
                                                                 "max_score": 100, "is_published": True})).json()
    ids = {}
    for st, score in ((b, 59), (a, 75)):
        r = await client.post(f"/api/tests/{t['id']}/results", headers=owner_h, json={"student_id": st["id"], "manual_score": score})
        ids[st["id"]] = r.json()["id"]
        await client.put(f"/api/attempts/{r.json()['id']}/review", headers=owner_h, json={"manual_score": score})
    assert (await client.get(f"/api/students/{b['id']}/certificates", headers=owner_h)).json()["items"] == []
    lst = (await client.get(f"/api/students/{a['id']}/certificates", headers=owner_h)).json()["items"]
    assert len(lst) == 1 and lst[0]["level_code"] == "A2" and lst[0]["score"] == 75
    c = lst[0]
    assert c["verify_url"].startswith("https://english.inbrain.kz/cert/")
    pdf = await client.get(f"/api/certificates/{c['id']}/pdf", headers=owner_h)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    token = c["verify_url"].rsplit("/", 1)[1]
    pub = (await client.get(f"/api/public/certificates/{token}")).json()
    assert pub["valid"] is True and "score" not in pub and pub["level_code"] == "A2"
    assert (await client.get("/api/public/certificates/nope-nope-nope")).status_code == 404
    # a second call for the same attempt keeps one certificate
    from app.models import Attempt, Test
    from app.services.certificates import on_final_done
    att, tt = await db.get(Attempt, ids[a["id"]]), await db.get(Test, t["id"])
    await on_final_done(db, att, tt)
    await db.commit()
    rows = list(await db.scalars(select(Certificate).where(Certificate.student_id == a["id"])))
    assert len(rows) == 1
    # a teacher of the other branch cannot reach it
    other = await make_staff(db, "branch_admin", ["Север"], "+77090003101", "Чужой админ")
    await db.commit()
    h = await login(client, other.phone)
    assert (await client.get(f"/api/certificates/{c['id']}/pdf", headers=h)).status_code == 404
    # re-check below 60 % revokes it, the public page says so
    att.score = 40
    await on_final_done(db, att, tt)
    await db.commit()
    assert (await client.get(f"/api/public/certificates/{token}")).json()["valid"] is False
    assert (await client.get(f"/api/certificates/{c['id']}/pdf", headers=owner_h)).status_code == 403


async def test_final_bonus_backfill_old_scores(db, client, owner_h, capsys):
    """Owner 17.12.2026: November finals typed in by hand pay the teacher too, dated the test day; never twice."""
    from datetime import date

    from app.models import Accrual, OldTestScore
    from app.modules.assessment.router import final_bonus_backfill
    from tests.test_security import _world

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    db.add(OldTestScore(student_id=a["id"], level_id=g["level_id"], kind="final", number=1, score=70, max_score=100, taken_on=date.today()))
    db.add(OldTestScore(student_id=b["id"], level_id=g["level_id"], kind="final", number=1, score=50, max_score=100, taken_on=date.today()))
    await db.commit()
    await final_bonus_backfill(db, False)
    assert "1 bonuses, 1000 tg" in capsys.readouterr().out
    await final_bonus_backfill(db, True)
    await final_bonus_backfill(db, True)
    rows = list(await db.scalars(select(Accrual).where(Accrual.kind == "final_test", Accrual.user_id == teacher.id)))
    assert len(rows) == 1 and rows[0].day == date.today()
    # owner 17.12.2026: the teacher's pay page shows it apart, with the student and the score
    pp = (await client.get(f"/api/payroll/person?user_id={teacher.id}", headers=owner_h)).json()
    assert pp["final_total"] == 1000 and pp["finals"][0]["score"] == "70/100" and pp["finals"][0]["group"] == g["name"]


async def test_final_bonus_group_moved_up(db, client, owner_h, capsys):
    """A group moves to the next level after its final (its level is rewritten): the teacher of that day still gets it."""
    from datetime import date

    from app.models import Accrual, Group, Level, OldTestScore
    from app.modules.assessment.router import final_bonus_backfill
    from tests.test_security import _world

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    old = await db.get(Level, g["level_id"])
    up = Level(name="Next level", code="NXT", color="#123456", lesson_price=1000, order=99, track="adults", duration_months=3)
    db.add(up)
    await db.flush()
    old.next_level_id = up.id
    (await db.get(Group, g["id"])).level_id = up.id
    db.add(OldTestScore(student_id=a["id"], level_id=old.id, kind="final", number=1, score=80, max_score=100, taken_on=date.today()))
    await db.commit()
    await final_bonus_backfill(db, True)
    assert "1 bonuses" in capsys.readouterr().out
    assert await db.scalar(select(Accrual.id).where(Accrual.kind == "final_test", Accrual.user_id == teacher.id))


async def test_claude_connector_task_review_and_content_plan(db, client, owner_h):
    """Owner 17.12.2026: the connector may create a task and add a review (nothing else) and reads the content plan."""
    from datetime import date

    from app.models import AuditLog, GisReview, Task
    from tests.conftest import branch_id
    from tests.test_dec07 import _rpc

    path = (await client.post("/api/ai-access", headers=owner_h, json={"name": "Claude"})).json()["path"]
    u = await make_staff(db, "sales", ["Янги шахар"], "+77090003201", "Исполнитель")
    y = await branch_id(db, "Янги шахар")
    await db.commit()
    r = (await _rpc(client, path, "tools/call", {"name": "school_create_task", "arguments": {
        "title": "Позвонить родителям", "assignee_ids": [u.id], "due_at": "2026-12-20", "branch_id": y}}))["result"]
    assert not r["isError"], r
    assert await db.scalar(select(Task.id).where(Task.title == "Позвонить родителям"))
    r = (await _rpc(client, path, "tools/call", {"name": "school_create_review", "arguments": {
        "branch_id": y, "author": "Айгерим", "rating": 5, "body": "Отличная школа", "posted_on": date.today().isoformat()}}))["result"]
    assert not r["isError"], r
    assert await db.scalar(select(GisReview.id).where(GisReview.author == "Айгерим"))
    # a field outside the list is not passed on; another write is not a tool
    bad = await _rpc(client, path, "tools/call", {"name": "school_delete_student", "arguments": {}})
    assert "error" in bad
    got = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {
        "path": "/content-plan/items", "params": {"date_from": "2026-12-01", "date_to": "2026-12-31", "status": "late"}}}))["result"]
    assert not got["isError"], got
    assert await db.scalar(select(AuditLog.id).where(AuditLog.action == "ai.write"))


async def test_call_record_is_streamed(db, client, owner_h, monkeypatch):
    """Owner 17.12.2026: «▶ Запись» on a call with a talk; the Binotel link never reaches the page."""
    from datetime import UTC, datetime

    from app.models import AuditLog, PhoneCall
    from app.services import binotel

    async def fake(ext):
        assert ext == "g-1"
        return b"ID3audio", "audio/mpeg"
    monkeypatch.setattr(binotel, "record", fake)
    monkeypatch.setattr(binotel, "ready", lambda: True)
    c = PhoneCall(external_id="g-1", started_at=datetime.now(UTC), incoming=True, phone="+77010000000", disposition="ANSWER",
                  answered=True, waitsec=3, billsec=40)
    m = PhoneCall(external_id="g-2", started_at=datetime.now(UTC), incoming=True, phone="+77010000000", disposition="NOANSWER",
                  answered=False, waitsec=9, billsec=0)
    db.add_all([c, m])
    await db.commit()
    r = await client.get(f"/api/crm/calls/record?call_id={c.id}", headers=owner_h)
    assert r.status_code == 200 and r.content == b"ID3audio" and r.headers["content-type"].startswith("audio/")
    assert (await client.get("/api/crm/calls/record?ext=g-1", headers=owner_h)).status_code == 200
    assert (await client.get(f"/api/crm/calls/record?call_id={m.id}", headers=owner_h)).status_code == 400
    assert await db.scalar(select(AuditLog.id).where(AuditLog.action == "call.listen"))
    t = await make_staff(db, "teacher", ["Янги шахар"], "+77090003301", "Учитель")
    await db.commit()
    assert (await client.get(f"/api/crm/calls/record?call_id={c.id}", headers=await login(client, t.phone))).status_code == 403
