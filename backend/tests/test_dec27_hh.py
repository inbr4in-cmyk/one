"""hh.kz in «Найм» (owner 27.12.2026): the owner connects the employer account, links vacancies, responses become
candidates once, the funnel answers back on hh.kz; the secret and tokens never come back to the browser."""
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import select

from app.models import Setting
from app.models.hiring import Candidate
from app.services import hh
from app.services import hiring as svc
from tests.conftest import branch_id, login, make_staff
from tests.test_dec24b import YANGI, _vacancy

SECRET = "s3cr3t-value"
calls: list[tuple] = []


def _resume(rid):
    return {"id": rid, "first_name": "Айгерим", "last_name": "Серикова", "title": "Учитель английского",
            "contact": [{"type": {"id": "cell"}, "value": {"formatted": "+7 701 555 44 33"}}, {"type": {"id": "email"}, "value": "a@x.kz"}],
            "language": [{"id": "eng", "level": {"name": "C1"}}, {"id": "rus", "level": {"name": "Родной"}}],
            "experience": [{"company": "School", "position": "Teacher", "start": "2021-09-01", "end": None, "description": "IELTS"}],
            "education": {"primary": [{"name": "ЮКУ", "result": "Филология", "year": 2020}]}, "area": {"name": "Шымкент"}}


async def fake(method, url, *, token=None, data=None, params=None, json=None):
    calls.append((method, url, token, data))
    path = url.replace(hh.API, "")
    if path == "/token":
        assert data["client_secret"] == SECRET
        return httpx.Response(200, json={"access_token": "acc", "refresh_token": "ref", "expires_in": 3600})
    assert token == "acc" and params["host"] == "hh.kz"
    if path == "/me":
        return httpx.Response(200, json={"first_name": "Иван", "employer": {"id": "77", "name": "One English"}, "manager": {"id": 5}})
    if path == "/employers/77/vacancies/active":
        return httpx.Response(200, json={"items": [{"id": "900", "name": "Учитель", "area": {"name": "Шымкент"}}], "pages": 1})
    if path == "/negotiations/response":
        return httpx.Response(200, json={"pages": 1, "items": [
            {"id": "n1", "resume": {"id": "r1", "url": f"{hh.API}/resumes/r1", "alternate_url": "https://hh.kz/resume/r1"}}]})
    if path == "/resumes/r1":
        return httpx.Response(200, json=_resume("r1"))
    if path == "/negotiations/n1":
        return httpx.Response(200, json={"actions": [{"id": "invitation", "method": "PUT", "url": f"{hh.API}/negotiations/invitation/n1"},
                                                     {"id": "discard_by_employer", "method": "PUT", "url": f"{hh.API}/negotiations/discard_by_employer/n1"}]})
    if path.startswith("/negotiations/invitation/") or path.startswith("/negotiations/discard_by_employer/"):
        return httpx.Response(204)
    return httpx.Response(404)


async def test_connect_import_and_answer(db, client, owner, owner_h, monkeypatch):
    monkeypatch.setattr(hh, "_http", fake)
    calls.clear()
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    r = await client.put("/api/hh", headers=owner_h, json={"client_id": "CID", "client_secret": SECRET, "invite": True, "reject": True,
                                                           "invite_text": "", "reject_text": ""})
    assert r.status_code == 200 and r.json()["secret_set"] and SECRET not in r.text
    raw = await db.scalar(select(Setting).where(Setting.key == "hh"))
    assert SECRET not in str(raw.value)
    url = (await client.get("/api/hh/connect", headers=owner_h)).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == ["CID"] and q["redirect_uri"][0].endswith("/api/hh/callback")
    bad = await client.get("/api/hh/callback", params={"code": "c", "state": "wrong"})
    assert bad.status_code == 302 and bad.headers["location"].endswith("hh=error")
    ok = await client.get("/api/hh/callback", params={"code": "c", "state": q["state"][0]})
    assert ok.status_code == 302 and ok.headers["location"].endswith("hh=ok")
    again = await client.get("/api/hh/callback", params={"code": "c", "state": q["state"][0]})  # one-time state
    assert again.headers["location"].endswith("hh=error")
    st = (await client.get("/api/hh", headers=owner_h)).json()
    assert st["connected"] and st["employer_id"] == "77" and "acc" not in str(st) and "ref" not in str(st.get("answer"))
    assert (await client.get("/api/hh/vacancies", headers=owner_h)).json()[0]["id"] == "900"
    assert (await client.put(f"/api/hh/link/{v['id']}", headers=owner_h, json={"hh_id": "900"})).status_code == 200

    res = (await client.post("/api/hh/sync", headers=owner_h)).json()
    assert res["added"] == 1
    assert (await client.post("/api/hh/sync", headers=owner_h)).json()["added"] == 0  # once each
    c = await db.scalar(select(Candidate).where(Candidate.hh_negotiation_id == "n1"))
    assert c.full_name == "Серикова Айгерим" and c.source == "hh" and c.phone and c.vacancy_id == v["id"] and c.branch_id == bid
    assert c.english_claimed == "C1" and c.experience[0]["place"] == "School" and c.consent_at

    st_int = await svc.stage(db, "interview_set")
    r = await client.post(f"/api/hiring/candidates/{c.id}/stage", headers=owner_h, json={"stage_id": st_int.id})
    assert r.status_code == 200, r.text
    inv = [x for x in calls if "/negotiations/invitation/" in x[1]]
    assert inv and inv[0][0] == "PUT" and "собеседование" in inv[0][3]["message"]
    reason = (await svc.config(db))["reject_reasons"][0]
    r = await client.post(f"/api/hiring/candidates/{c.id}/reject", headers=owner_h, json={"reason": reason, "note": "x"})
    assert r.status_code == 200, r.text
    assert any("/discard_by_employer/" in x[1] for x in calls)


async def test_owner_only_and_failure_is_noted(db, client, owner, owner_h, monkeypatch):
    await make_staff(db, "branch_admin", [YANGI], "+77015550001")
    h = await login(client, "+77015550001")
    for m, u in (("get", "/api/hh"), ("get", "/api/hh/connect"), ("post", "/api/hh/sync"), ("get", "/api/hh/vacancies")):
        assert (await getattr(client, m)(u, headers=h)).status_code == 403
    assert (await client.put("/api/hh", headers=h, json={"client_id": "x"})).status_code == 403
    # not connected: connect needs the keys, sync does nothing
    assert (await client.get("/api/hh/connect", headers=owner_h)).status_code == 400
    assert (await client.post("/api/hh/sync", headers=owner_h)).json()["skipped"]

    async def down(*a, **k):
        raise hh.HHError("hh.kz недоступен (ConnectError)")
    monkeypatch.setattr(hh, "_http", fake)
    await client.put("/api/hh", headers=owner_h, json={"client_id": "CID", "client_secret": SECRET})
    q = parse_qs(urlparse((await client.get("/api/hh/connect", headers=owner_h)).json()["url"]).query)
    await client.get("/api/hh/callback", params={"code": "c", "state": q["state"][0]})
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    await client.put(f"/api/hh/link/{v['id']}", headers=owner_h, json={"hh_id": "900"})
    await client.post("/api/hh/sync", headers=owner_h)
    c = await db.scalar(select(Candidate).where(Candidate.hh_negotiation_id == "n1"))
    monkeypatch.setattr(hh, "_http", down)
    st_int = await svc.stage(db, "interview_set")
    r = await client.post(f"/api/hiring/candidates/{c.id}/stage", headers=owner_h, json={"stage_id": st_int.id})
    assert r.status_code == 200 and any("hh.kz: не удалось" in (e.get("text") or "") for e in r.json()["events"])
    res = (await client.post("/api/hh/sync", headers=owner_h)).json()
    assert "error" in res and res["state"]["last_error"]
