"""Owner 28.12.2026: a substitute may come from the other branch; «Откуда узнал» can be changed in the lead card."""
from sqlalchemy import select

from app.models import LeadEvent
from tests.conftest import branch_id, make_staff
from tests.test_core_learning import YANGI, _lesson_now, _setup

SEVER = "Север"


async def test_substitute_from_other_branch(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    sub = await make_staff(db, "teacher", [SEVER], "+77020000805", "Учитель Север")
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.post(f"/api/lessons/{lesson.id}/substitute", headers=owner_h, json={"teacher_id": sub.id})
    assert r.status_code == 200, r.text
    assert r.json()["actual_teacher_id"] == sub.id


async def test_change_lead_source(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    lead = (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Айша", "phone": "+77017770011", "branch_id": bid,
                                                                       "source": "whatsapp"})).json()
    assert (await client.patch(f"/api/crm/leads/{lead['id']}", headers=owner_h, json={"source": "nope"})).status_code == 400
    r = await client.patch(f"/api/crm/leads/{lead['id']}", headers=owner_h, json={"source": "instagram"})
    assert r.status_code == 200, r.text and r.json()["source"] == "instagram"
    ev = (await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead["id"], LeadEvent.text.like("Источник:%→%")))).all()
    assert len(ev) == 1 and ev[0].meta["was"] == "whatsapp"


async def test_connector_gets_call_recording(db, client, owner_h, monkeypatch):
    """Owner 28.12.2026: his Claude fetches a call's recording through the connector instead of downloading it by hand."""
    from datetime import UTC, datetime

    from app.models import PhoneCall
    from app.services import binotel
    from tests.test_dec07 import _rpc

    async def fake(ext):
        return b"ID3audio", "audio/mpeg"
    monkeypatch.setattr(binotel, "record", fake)
    monkeypatch.setattr(binotel, "ready", lambda: True)
    c = PhoneCall(external_id="g-9", started_at=datetime.now(UTC), incoming=True, phone="+77010000009", disposition="ANSWER",
                  answered=True, waitsec=3, billsec=40)
    db.add(c)
    await db.commit()
    path = (await client.post("/api/ai-access", headers=owner_h, json={"name": "Claude"})).json()["path"]
    got = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {"path": "/crm/calls/record", "params": {"call_id": c.id}}}))["result"]
    assert not got["isError"] and got["content"][0]["type"] == "audio" and got["content"][0]["mimeType"] == "audio/mpeg"
    other = (await _rpc(client, path, "tools/call", {"name": "school_read", "arguments": {"path": "/students/1/pdf"}}))["result"]
    assert other["isError"]
