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
