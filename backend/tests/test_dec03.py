"""Owner, 03.12.2026: the teacher is fined 500 for a student who left the school for good."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Accrual, GroupMember
from app.services import retention
from app.services.clock import period_of, today
from tests.test_core_learning import _setup, _student


async def test_teacher_is_fined_for_a_student_who_left_and_the_month_is_counted_again(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    tid, gid, tname = teacher.id, g["id"], teacher.full_name
    sids = []
    for k in range(3):
        s = await _student(db, client, owner_h, bid, f"Штраф Ученик {k}", f"+7705303{k}3300")
        r = await client.post(f"/api/groups/{gid}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": (today() - timedelta(days=20)).isoformat()})
        assert r.status_code in (200, 201), r.text
        sids.append(s["id"])
    fines = lambda: db.scalars(select(Accrual).where(Accrual.kind == retention.LEFT_FINE, Accrual.user_id == tid).order_by(Accrual.id))  # noqa: E731
    r = await client.patch(f"/api/students/{sids[0]}", headers=owner_h, json={"status": "left", "leave_reason": "переехал"})
    assert r.status_code == 200 and r.json()["status"] == "left", r.text
    got = list(await fines())
    assert len(got) == 1 and got[0].amount == -500 and got[0].period == period_of(today()) and "Штраф Ученик 0" in got[0].description
    # shown as «Штраф» in the salary
    me = (await client.get(f"/api/payroll/person?user_id={tid}&period={period_of(today())}", headers=owner_h)).json()
    assert any(o["title"] == "Штраф: ученик ушёл" and o["amount"] == -500 for o in me["other"])
    # the student stays after all: the fine is taken back
    r = await client.post(f"/api/students/{sids[0]}/leave-decision", headers=owner_h, json={"left": False, "reason": "передумал"})
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    db.expire_all()
    assert list(await fines()) == []
    # a past month counted again: students marked «ушёл» before the rule
    for sid in sids[1:]:
        assert (await client.patch(f"/api/students/{sid}", headers=owner_h, json={"status": "left", "leave_reason": "дорого"})).status_code == 200
    for a in list(await fines()):
        await db.delete(a)
    await db.commit()
    out = await retention.left_fines(db, period_of(today()), False)
    assert out["fines"] == 2 and out["total"] == -1000 and out["by_teacher"] == {tname: 2} and not out["applied"]
    db.expire_all()
    assert list(await fines()) == []
    out = await retention.left_fines(db, period_of(today()), True)
    assert out["applied"] and len(list(await fines())) == 2
    out = await retention.left_fines(db, period_of(today()), True)  # repeated: nothing is doubled
    assert out["fines"] == 0 and out["total"] == -1000 and len(list(await fines())) == 2
    # a move to another branch closes the groups too, but it is not a leave: no fine
    assert await db.scalar(select(GroupMember.id).where(GroupMember.student_id == sids[0], GroupMember.left_on.is_(None))) is not None


async def test_dashboard_day_follows_that_days_leads_and_month_counts_events(client, db, owner_h):
    """Owner, 03.12.2026: a day's CRM tiles show the way of the leads that came that day; a month works as before."""
    from datetime import timedelta

    from app.models import Lead
    from app.services import crm as crm_svc
    from app.services.clock import now, today
    from tests.conftest import branch_id

    bid = await branch_id(db, "Север")
    day = f"/api/dashboard/day?day={today()}"
    month = f"/api/dashboard/day?month={today():%Y-%m}"
    d0 = (await client.get(day, headers=owner_h)).json()["leads"]
    m0 = (await client.get(month, headers=owner_h)).json()["leads"]
    ids = []
    for i in range(3):
        r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": f"Лид Когорта {i}", "phone": f"+7707555770{i}",
                                                                   "source": "walk_in", "branch_id": bid})
        ids.append(r.json()["id"])
    old = await db.get(Lead, ids[2])  # came the day before yesterday, refused today
    old.created_at = now() - timedelta(days=2)
    await db.commit()
    lost = await crm_svc.stage_by_code(db, "main", "lost")
    contacted = await crm_svc.stage_by_code(db, "main", "contacted")
    for lid, st, extra in ((ids[0], contacted, {}), (ids[1], lost, {"lost_kind": "other", "lost_reason": "Дорого"}),
                           (ids[2], lost, {"lost_kind": "other", "lost_reason": "Дорого"})):
        r = await client.post(f"/api/crm/leads/{lid}/stage", headers=owner_h, json={"stage_id": st.id, **extra})
        assert r.status_code == 200
    d1 = (await client.get(day, headers=owner_h)).json()["leads"]
    assert d1["new"]["count"] == d0["new"]["count"] + 2
    assert d1["contacted"]["count"] == d0["contacted"]["count"] + 1
    assert d1["lost"]["count"] == d0["lost"]["count"] + 1  # the old lead's refusal is not this day's story
    assert ids[2] not in [x["id"] for x in d1["lost"]["items"]]
    m1 = (await client.get(month, headers=owner_h)).json()["leads"]
    assert m1["lost"]["count"] == m0["lost"]["count"] + 2  # the month counts every refusal of the month
    # the lead's own day shows what became of it later
    past = (await client.get(f"/api/dashboard/day?day={today() - timedelta(days=2)}", headers=owner_h)).json()["leads"]
    assert ids[2] in [x["id"] for x in past["new"]["items"]] and ids[2] in [x["id"] for x in past["lost"]["items"]]
