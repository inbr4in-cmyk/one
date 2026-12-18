"""Owner, 18.12.2026: «Диагностика» — the placement test link from a lead, the result with the level, the result in the
student card after the lead becomes a student, a retake with the difference."""
from sqlalchemy import select

from app.models import Diagnostic, Lead
from tests.conftest import branch_id
from tests.test_core_learning import YANGI

PAGE = """<!DOCTYPE html><html><head><title>t</title></head><body><script>
const SP=new URLSearchParams(location.search);const MODE=(location.hash==="#student")?"student":"staff";
const C=[{n:"Beginner",c:"A1",m:3},{n:"Elementary",c:"A2",m:4},{n:"Pre-Intermediate",c:"A2+ / B1",m:4}];
window.claude?.use?.("db");
</script></body></html>"""


async def _load(client, owner_h, tmp_path, monkeypatch, kind="adults"):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    r = await client.post(f"/api/diagnostics/templates/{kind}", headers=owner_h, files={"file": ("t.html", PAGE, "text/html")})
    assert r.status_code == 200, r.text
    assert [x["name"] for x in r.json()["levels"]] == ["Beginner", "Elementary", "Pre-Intermediate"]


def _rec(rid, all_, ci, g):
    return {"id": rid, "all": all_, "ci": ci, "pct": {"g": g, "v": all_}, "topics": ["Past Simple"], "data": {"screen": "report", "ver": 3}}


async def test_lead_diagnostic_then_student_retake(db, client, owner_h, tmp_path, monkeypatch):
    await _load(client, owner_h, tmp_path, monkeypatch)
    bad = await client.post("/api/diagnostics/templates/kids", headers=owner_h, files={"file": ("x.html", "<html>hi</html>", "text/html")})
    assert bad.status_code == 400
    bid = await branch_id(db, YANGI)
    lead = (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Диагностика Клиент", "phone": "+77052228770",
                                                                         "branch_id": bid})).json()
    assert (await client.post(f"/api/crm/leads/{lead['id']}/diagnostics", headers=owner_h, json={"kind": "kids"})).status_code == 400
    link = (await client.post(f"/api/crm/leads/{lead['id']}/diagnostics", headers=owner_h, json={"kind": "adults"})).json()
    page = (await client.get(f"/api/public/diag/{link['token']}")).json()
    assert page["status"] == "sent" and "window.__OE_STUDENT" in page["html"] and 'location.hash==="#student"' not in page["html"]
    r = await client.post(f"/api/public/diag/{link['token']}/result", json=_rec("k1", 35, 1, 30))
    assert r.status_code == 200
    assert (await client.get(f"/api/public/diag/{link['token']}")).json()["status"] == "done"
    rows = (await client.get(f"/api/crm/leads/{lead['id']}/diagnostics", headers=owner_h)).json()
    assert rows[0]["level_name"] == "Elementary" and rows[0]["score"] == 35 and rows[0]["token"] is None
    # the lead becomes a student: the result is in the student card
    l = await db.get(Lead, lead["id"])
    from app.models import Student
    s = Student(full_name="Диагностика Клиент", branch_id=bid, lead_id=l.id)
    db.add(s)
    await db.flush()
    l.student_id = s.id
    await db.commit()
    rows = (await client.get(f"/api/students/{s.id}/diagnostics", headers=owner_h)).json()
    assert len(rows) == 1
    # a retake after the level: the difference is counted
    again = (await client.post(f"/api/students/{s.id}/diagnostics", headers=owner_h, json={"kind": "adults"})).json()
    await client.post(f"/api/public/diag/{again['token']}/result", json=_rec("k2", 52, 2, 55))
    rows = (await client.get(f"/api/students/{s.id}/diagnostics", headers=owner_h)).json()
    assert rows[0]["diff"]["score"] == 17 and rows[0]["diff"]["level_up"] == 1
    assert {p["key"]: p["value"] for p in rows[0]["diff"]["parts"]}["g"] == 25
    rep = (await client.get(f"/api/diagnostics/{rows[0]['id']}/report", headers=owner_h)).json()
    assert '"k1"' in rep["html"] and '"k2"' in rep["html"]
    # the teacher finishes writing on the report: the same result is updated
    r = await client.put(f"/api/diagnostics/{rows[0]['id']}/record", headers=owner_h, json=_rec("k2", 58, 2, 55))
    assert r.status_code == 200 and r.json()["id"] == rows[0]["id"]
    assert (await db.scalar(select(Diagnostic.score).where(Diagnostic.id == rows[0]["id"]))) == 58
