"""Owner, 18.12.2026: every student who passed the Final Test well has his own certificate, also when the result was
typed in by hand; the student's road («Карта обучения») shows it with its date and QR."""
from sqlalchemy import select


async def test_typed_final_certificate_on_map(db, client, owner_h):
    from app.models import Certificate, Student
    from tests.test_security import _world

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    lid = g["level_id"]
    r = await client.post(f"/api/students/{b['id']}/old-tests", headers=owner_h,
                          json={"level_id": lid, "kind": "final", "score": 55, "max_score": 100})
    assert r.status_code == 201, r.text
    assert (await client.get(f"/api/students/{b['id']}/certificates", headers=owner_h)).json()["items"] == []
    r = await client.post(f"/api/students/{a['id']}/old-tests", headers=owner_h,
                          json={"level_id": lid, "kind": "final", "score": 80, "max_score": 100})
    assert r.status_code == 201, r.text
    items = (await client.get(f"/api/students/{a['id']}/certificates", headers=owner_h)).json()["items"]
    assert len(items) == 1 and items[0]["score"] == 80
    pdf = await client.get(f"/api/certificates/{items[0]['id']}/pdf", headers=owner_h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    m = (await client.get(f"/api/students/{a['id']}/map", headers=owner_h)).json()
    row = next(x for x in m["levels"] if x["id"] == lid)
    assert row["certificate"]["id"] == items[0]["id"] and row["certificate"]["qr"].startswith("data:image/svg+xml")
    assert row["certificate"]["verify_url"].endswith("/cert/" + (await db.get(Certificate, items[0]["id"])).token)
    # the job finds nothing more to issue; removing the typed result revokes the certificate
    from app.services import certificates as svc
    await svc.backfill(db, False)
    r = await client.delete(f"/api/students/{a['id']}/old-tests/{r.json()['id']}", headers=owner_h)
    assert r.status_code == 204
    c = await db.scalar(select(Certificate).where(Certificate.student_id == a["id"]).execution_options(populate_existing=True))
    assert c.revoked_at is not None
    assert (await db.get(Student, a["id"])) is not None
