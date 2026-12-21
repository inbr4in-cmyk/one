"""Owner, 21.12.2026: on the 20th every teacher gets a task per student; its closing text goes to the parent's chat and
the cabinet «Обратная связь»."""
from datetime import date

from sqlalchemy import select

from app.models import ChatMessage, ParentFeedback, Task
from app.modules.work import feedback_task
from app.services.clock import today
from tests.conftest import login
from tests.test_core_learning import _setup, _student


async def test_monthly_feedback_task_to_parent(db, client, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    a = await _student(db, client, owner_h, bid, "Ученик Один", "+77051113301")
    b = await _student(db, client, owner_h, bid, "Ученик Два", "+77051113302")
    for s in (a, b):
        assert (await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})).status_code == 201
    d = date(2026, 12, 20)
    assert await feedback_task.make(db, d) == 2
    assert await feedback_task.make(db, d) == 0  # once a month
    th = await login(client, teacher.phone)
    t = await db.scalar(select(Task).where(Task.auto_kind == "parent_feedback", Task.link_id == a["id"]))
    r = await client.patch(f"/api/tasks/{t.id}", headers=th, json={"status": "done"})
    assert r.status_code == 400  # the text is a must
    r = await client.patch(f"/api/tasks/{t.id}", headers=th, json={"status": "done", "result": "Читает хорошо, нужно больше говорить."})
    assert r.status_code == 200, r.text
    f = await db.scalar(select(ParentFeedback).where(ParentFeedback.student_id == a["id"]))
    assert f.method == "chat" and f.teacher_id == teacher.id
    msg = await db.scalar(select(ChatMessage).where(ChatMessage.sender_id == teacher.id))
    assert "Читает хорошо" in msg.text and "Ученик Один" in msg.text
    rows = (await client.get(f"/api/students/{a['id']}/parent-feedback", headers=owner_h)).json()["items"]
    assert rows[0]["text"].startswith("Читает") and rows[0]["method_title"] == "Чат"
    # feedback from the card closes the other task of the month
    r = await client.post(f"/api/students/{b['id']}/parent-feedback", headers=th,
                          json={"given_on": today().isoformat(), "method": "call", "text": "Позвонил маме"})
    assert r.status_code == 201, r.text
    tb = await db.scalar(select(Task).where(Task.auto_kind == "parent_feedback", Task.link_id == b["id"]))
    await db.refresh(tb)
    assert tb.status == ("done" if today().strftime("%Y-%m") == "2026-12" else "new")
