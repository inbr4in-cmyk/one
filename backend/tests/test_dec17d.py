"""«Справка об обучении» (owner's ТЗ, 17.12.2026): numbers, missing data, scan, void, cabinet, branch scope."""
from tests.conftest import login, make_staff
from tests.test_chats import _portal_login, _world

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


async def test_reference_staff_flow(db, client, owner_h):
    from app.models import StudyReference
    from app.services.clock import today

    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    r = await client.get(f"/api/students/{a['id']}/reference/check", headers=owner_h)
    assert r.status_code == 200, r.text
    assert any("ИП" in x for x in r.json()["blocks"]) and "gender" in r.json()["missing"]
    assert (await client.put("/api/references/legal", headers=owner_h, json={"ip_name": "ИП «Шахристан»", "director": "Сулейменова А.О."})).status_code == 200
    body = {"purpose": "в школу №5", "with_birth": False, "gender": "f"}
    r = await client.post(f"/api/students/{a['id']}/references", headers=owner_h, json=body)
    assert r.status_code == 201, r.text
    ref = r.json()
    assert ref["number"] == f"С-{today().year}-0001" and ref["status"] == "sign"
    assert (await client.post(f"/api/students/{a['id']}/references", headers=owner_h, json=body)).status_code == 409
    pdf = await client.get(f"/api/references/{ref['id']}/pdf", headers=owner_h)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    up = await client.post(f"/api/references/{ref['id']}/scan", headers=owner_h, files={"file": ("s.png", PNG, "image/png")})
    assert up.status_code == 200 and up.json()["status"] == "ready", up.text
    r2 = (await client.post(f"/api/students/{a['id']}/references", headers=owner_h, json=body)).json()
    assert r2["number"].endswith("-0002")
    v = await client.post(f"/api/references/{r2['id']}/void", headers=owner_h, json={"reason": "ошибка в назначении"})
    assert v.json()["status"] == "void"
    j = (await client.get("/api/references?q=0002", headers=owner_h)).json()
    assert len(j["items"]) == 1 and j["items"][0]["status"] == "void"
    # an office manager of the other branch sees none of it
    om = await make_staff(db, "office_manager", ["Север"], "+77090004001", "Офис Север")
    await db.commit()
    h = await login(client, om.phone)
    assert (await client.get(f"/api/references/{ref['id']}/pdf", headers=h)).status_code == 404
    assert (await client.get("/api/references", headers=h)).json()["items"] == []
    # a teacher has no button
    assert (await client.get(f"/api/students/{a['id']}/reference/check", headers=await login(client, teacher.phone))).status_code == 403
    # the issued text does not change when the card changes
    row = await db.get(StudyReference, ref["id"])
    assert row.data["purpose"] == "в школу №5" and row.data["birth"] is None


async def test_reference_from_cabinet(db, client, owner_h):
    _, _, g, (a, b) = await _world(db, client, owner_h)
    await client.put("/api/references/legal", headers=owner_h, json={"ip_name": "ИП «Шахристан»", "director": "Сулейменова А.О."})
    sa = await _portal_login(db, client, a["user_id"])
    p = (await client.get(f"/api/portal/students/{a['id']}/reference", headers=sa)).json()
    assert p["can_request"] and p["preview"]["groups"] == g["name"]
    r = await client.post(f"/api/portal/students/{a['id']}/references", headers=sa, json={})
    assert r.status_code == 201 and r.json()["status"] == "review" and r.json()["number"] is None  # no gender, no birth date
    assert (await client.post(f"/api/portal/students/{a['id']}/references", headers=sa, json={})).status_code == 409
    # another student's справка is closed
    assert (await client.get(f"/api/portal/students/{b['id']}/reference", headers=sa)).status_code == 404
    # the manager fills the card and issues it: number given, scan not yet → no download in the cabinet
    r = await client.post(f"/api/students/{a['id']}/references", headers=owner_h,
                          json={"gender": "m", "birth_date": "2012-05-01"})
    assert r.status_code == 201 and r.json()["number"], r.text
    rid = r.json()["id"]
    assert (await client.get(f"/api/portal/references/{rid}/scan", headers=sa)).status_code == 403
    await client.post(f"/api/references/{rid}/scan", headers=owner_h, files={"file": ("s.png", PNG, "image/png")})
    got = await client.get(f"/api/portal/references/{rid}/scan", headers=sa)
    assert got.status_code == 200 and got.content == PNG
    pb = await _portal_login(db, client, b["user_id"])
    assert (await client.get(f"/api/portal/references/{rid}/scan", headers=pb)).status_code == 404

