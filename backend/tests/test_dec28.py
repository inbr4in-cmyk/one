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
