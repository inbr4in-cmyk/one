"""Owner's ТЗ «что взять из Xrox» (26.12.2026): «Недожатые», repeated touches as manager tasks, «Не писать»."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Conversation, ExternalContact, ExternalMessage, Lead, LeadStage, Task
from app.models.work import TaskStatus
from app.services import touches
from app.services.clock import at_local, now
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def _lead(db, client, h, bid, name="Алия", phone="+77017771100", text="Сколько стоит курс?"):
    r = await client.post("/api/crm/leads", headers=h, json={"full_name": name, "phone": phone, "branch_id": bid, "source": "whatsapp"})
    assert r.status_code == 201, r.text
    lead = r.json()
    c = ExternalContact(channel="whatsapp", external_id=phone.strip("+"), phone=phone, lead_id=lead["id"])
    db.add(c)
    await db.flush()
    conv = Conversation(contact_id=c.id, channel="whatsapp", branch_id=bid, unread=0)
    db.add(conv)
    await db.flush()
    return lead, conv


def _msg(db, conv, direction, at, text, bot=False):
    db.add(ExternalMessage(conversation_id=conv.id, at=at, direction=direction, text=text, status="sent", bot=bot))


def _workday(days_ago=0):
    d = (now() - timedelta(days=days_ago)).date()
    t = at_local(d, __import__("datetime").time(11, 0))
    while __import__("app.services.clock", fromlist=["local"]).local(t).weekday() == 6:
        t += timedelta(days=1)
    return t


async def test_underdone_list_and_touches(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    mgr = await make_staff(db, "sales", [YANGI], "+77015550101", "Менеджер Продаж")
    lead, conv = await _lead(db, client, owner_h, bid)
    await client.patch(f"/api/crm/leads/{lead['id']}", headers=owner_h, json={"assignee_id": mgr.id})
    t0 = _workday() - timedelta(days=10)
    _msg(db, conv, "in", t0, "Сколько стоит курс?")
    _msg(db, conv, "out", t0 + timedelta(minutes=5), "Здравствуйте! 33 500 за месяц.")
    await db.commit()

    r = (await client.get("/api/crm/underdone", headers=owner_h)).json()
    row = next(x for x in r["items"] if x["id"] == lead["id"])
    assert row["days_silent"] >= 9 and row["last_dir"] == "out" and row["task"] is None and r["summary"]["no_task"] >= 1
    assert r["phones"] is True
    assert lead["phone"] in (await client.get("/api/crm/underdone/phones", headers=owner_h)).json()["phones"]
    mh = await login(client, mgr.phone)
    assert (await client.get("/api/crm/underdone/phones", headers=mh)).status_code == 403

    # off by default: nothing happens
    assert (await touches.tick(db, _workday()))["skipped"] == "off"
    cfg = {"enabled": True, "branch_ids": [bid], "days": [1, 3, 7], "ai": False, "texts": {}}
    assert (await client.put("/api/crm/touches/settings", headers=mh, json=cfg)).status_code == 403
    assert (await client.put("/api/crm/touches/settings", headers=owner_h, json=cfg)).status_code == 200
    sunday = _workday()
    while sunday.weekday() != 6:
        sunday += timedelta(days=1)
    assert (await touches.tick(db, sunday))["skipped"] == "hours"

    # «Отказ: не отвечает» needs the touches
    lost = await db.scalar(select(LeadStage).where(LeadStage.code == "lost"))
    r = await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": lost.id, "lost_kind": "no_answer"})
    assert r.status_code == 400 and "касаний" in r.text

    res = await touches.tick(db, _workday())
    await db.commit()
    assert res["tasks"] >= 1
    tk = await db.scalar(select(Task).where(Task.auto_kind == "touch", Task.link_id == lead["id"]))
    assert tk.extra["touch"] == 1 and tk.extra["lang"] == "ru" and "пробный" in tk.description
    assert (await touches.tick(db, _workday()))["tasks"] == 0  # one task at a time

    # the manager sends it: touch 1 counted, the next one waits 3 days
    w = _workday() + timedelta(minutes=30)
    _msg(db, conv, "out", w, tk.description)
    await db.commit()
    await touches.tick(db, w + timedelta(minutes=1))
    await db.commit()
    l = await db.get(Lead, lead["id"])
    await db.refresh(l)
    assert l.touch["n"] == 1 and "task_id" not in l.touch
    await db.refresh(tk)
    assert tk.status == TaskStatus.DONE

    # the client answers: touches stop, counter back to 0
    _msg(db, conv, "in", w + timedelta(minutes=2), "Спасибо, подумаю")
    await db.commit()
    await touches.tick(db, w + timedelta(minutes=3))
    await db.commit()
    await db.refresh(l)
    assert l.touch is None


async def test_kazakh_text_and_no_write(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    lead, conv = await _lead(db, client, owner_h, bid, "Айдана", "+77017771101", "Қанша тұрады?")
    t0 = _workday() - timedelta(days=5)
    _msg(db, conv, "in", t0, "Сабақ қанша тұрады?")
    _msg(db, conv, "out", t0 + timedelta(minutes=5), "Сәлеметсіз бе!")
    await db.commit()
    await client.put("/api/crm/touches/settings", headers=owner_h, json={"enabled": True, "branch_ids": [], "days": [1, 3, 7], "ai": False})
    await touches.tick(db, _workday())
    await db.commit()
    tk = await db.scalar(select(Task).where(Task.auto_kind == "touch", Task.link_id == lead["id"]))
    assert tk.extra["lang"] == "kk"
    r = await client.patch(f"/api/crm/leads/{lead['id']}", headers=owner_h, json={"no_write": True})
    assert r.status_code == 200 and r.json()["no_write"] is True
    await db.refresh(tk)
    assert tk.status == TaskStatus.CANCELLED
    await touches.tick(db, _workday() + timedelta(hours=1))
    assert await db.scalar(select(Task.id).where(Task.auto_kind == "touch", Task.link_id == lead["id"], Task.status == TaskStatus.NEW)) is None


async def test_when_write_grid(db, client, owner, owner_h):
    from datetime import date, datetime

    from app.models import PhoneCall
    bid = await branch_id(db, YANGI)
    lead, conv = await _lead(db, client, owner_h, bid, "Сая", "+77017771102")
    mon = at_local(date(2026, 12, 21), __import__("datetime").time(10, 15))  # a Monday
    _msg(db, conv, "in", mon, "Здравствуйте")
    _msg(db, conv, "in", mon + timedelta(minutes=2), "Есть кто?")  # same day: still one обращение
    _msg(db, conv, "in", mon + timedelta(days=1, hours=5), "Ау")  # Tuesday 15:15, answered
    _msg(db, conv, "out", mon + timedelta(days=1, hours=5, minutes=10), "Да, слушаю")
    db.add(PhoneCall(external_id="w-1", started_at=mon, incoming=True, phone="+77017771102", disposition="NOANSWER", answered=False,
                     waitsec=10, billsec=0))
    await db.commit()
    r = (await client.get("/api/crm/when-write", headers=owner_h, params={"date_from": "2026-12-21", "date_to": "2026-12-27"})).json()
    assert r["grid"][0][10] == {"n": 2, "lost": 2} and r["grid"][1][15] == {"n": 1, "lost": 0}
    assert r["total"] == {"chats": 2, "calls": 1, "lost": 2}
    only = (await client.get("/api/crm/when-write", headers=owner_h, params={"date_from": "2026-12-21", "date_to": "2026-12-27", "channel": "calls"})).json()
    assert only["total"] == {"chats": 0, "calls": 1, "lost": 1}
    _ = datetime
