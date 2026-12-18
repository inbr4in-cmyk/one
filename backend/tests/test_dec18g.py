"""Owner, 18.12.2026: the night bot answers Instagram/WhatsApp clients out of working hours, the manager gets a task with
the summary in the morning; a staff answer stops it; only the administrator sees «Бот»."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import BotSession, ExternalMessage, LeadEvent, Task
from app.modules.inbox.service import receive
from app.services import bot, meta
from tests.conftest import login, make_staff

NIGHT = datetime(2026, 12, 18, 18, 0, tzinfo=UTC)  # 23:00 in Shymkent, Friday
MORNING = datetime(2026, 12, 19, 4, 5, tzinfo=UTC)  # 09:05 Saturday

CFG = {"mode": "on", "channels": {"instagram": True, "whatsapp": True}, "start": "09:00", "end": "19:00", "days": [0, 1, 2, 3, 4, 5],
       "max_replies": 20, "delay": 20, "effort": "low", "prompt": "Школа ONE ENGLISH. 1 месяц — 33 500 тг."}


def test_hours_and_turns():
    cfg = {**bot.DEFAULT, **CFG}
    assert not bot.working(cfg, NIGHT) and bot.working(cfg, MORNING)
    assert bot.working(cfg, datetime(2026, 12, 20, 6, 0, tzinfo=UTC)) is False  # Sunday 11:00: the bot answers all day
    assert bot.next_open(cfg, NIGHT).hour == 9 and bot._when(cfg, NIGHT) == "завтра с 09:00"
    turns = bot._turns([("out", "старое"), ("in", "Сәлем"), ("in", "бағасы қанша?"), ("out", "33 500"), ("in", "рахмет")])
    assert [t["role"] for t in turns] == ["user", "assistant", "user"] and turns[0]["content"] == "Сәлем\nбағасы қанша?"


async def test_owner_only_and_settings(db, client, owner_h):
    r = await client.get("/api/bot", headers=owner_h)
    assert r.status_code == 200 and r.json()["config"]["mode"] == "off"
    await make_staff(db, "branch_admin", ["Янги шахар"], "+77015550901")
    h = await login(client, "+77015550901")
    assert (await client.get("/api/bot", headers=h)).status_code == 403
    assert (await client.put("/api/bot", headers=owner_h, json={**CFG, "prompt": ""})).status_code == 400
    assert (await client.put("/api/bot", headers=owner_h, json={**CFG, "start": "19:00", "end": "09:00"})).status_code == 400
    r = await client.put("/api/bot", headers=owner_h, json=CFG)
    assert r.status_code == 200 and r.json()["config"]["mode"] == "on"


async def test_night_answer_then_morning_task(db, client, owner_h, monkeypatch):
    await client.put("/api/bot", headers=owner_h, json=CFG)
    monkeypatch.setattr(bot, "key_ready", lambda: True)
    calls = []

    async def fake_answer(cfg, history, known, t=None):
        calls.append(history)
        return {"text": "Здравствуйте! Курс 33 500 тг в месяц. Для кого курс?", "data": {"name": "Аня", "age": "9"},
                "summary": "Спрашивала цену для ребёнка 9 лет"}

    async def fake_deliver(db_, conv, text):
        return meta.SendResult(True, "bot-out-1")

    monkeypatch.setattr(bot, "answer", fake_answer)
    monkeypatch.setattr(bot, "_deliver", fake_deliver)
    msg = await receive(db, channel="instagram", external_id="ig-night-1", message_id="m-night-1", text="Цена?", name="Аня",
                        at=NIGHT - timedelta(seconds=60))
    await db.commit()
    monkeypatch.setattr(bot, "now", lambda: NIGHT)
    assert (await bot.tick(db))["sent"] == 1
    out = await db.scalar(select(ExternalMessage).where(ExternalMessage.conversation_id == msg.conversation_id,
                                                        ExternalMessage.direction == "out"))
    assert out.bot and out.sender_id is None and out.text.startswith("Здравствуйте")
    assert await bot.tick(db) == {}  # the last message is ours: nothing to answer
    s = await db.scalar(select(BotSession).where(BotSession.conversation_id == msg.conversation_id))
    assert s.replies == 1 and s.data["age"] == "9" and calls[0][-1] == ("in", "Цена?")
    # inbox shows the bot as the sender
    r = await client.get(f"/api/inbox/conversations/{msg.conversation_id}/messages", headers=owner_h)
    assert r.json()[-1]["sender_name"] == "Бот" and r.json()[-1]["bot"] is True
    # morning: a note in the lead and a task with the summary
    monkeypatch.setattr(bot, "now", lambda: MORNING)
    assert (await bot.tick(db))["morning"] == 1
    await db.refresh(s)
    task = await db.get(Task, s.task_id)
    assert s.status == "done" and task.auto_kind == "bot" and "ребёнка 9 лет" in task.description and "Возраст: 9" in task.description
    note = await db.scalar(select(LeadEvent).where(LeadEvent.lead_id == s.lead_id, LeadEvent.kind == "note"))
    assert note.text.startswith("Итог ночного бота")
    rows = (await client.get("/api/bot/sessions", headers=owner_h)).json()
    assert rows[0]["task_id"] == task.id and rows[0]["data"][0] == {"label": "Имя", "value": "Аня"}


async def test_staff_answer_stops_and_off_mode(db, client, owner_h, monkeypatch):
    await client.put("/api/bot", headers=owner_h, json=CFG)
    monkeypatch.setattr(bot, "key_ready", lambda: True)
    sent = []

    async def fake_answer(cfg, history, known, t=None):
        sent.append(1)
        return {"text": "Ответ", "data": {}, "summary": None}

    async def fake_deliver(db_, conv, text):
        return meta.SendResult(True, f"bot-out-{len(sent)}")

    monkeypatch.setattr(bot, "answer", fake_answer)
    monkeypatch.setattr(bot, "_deliver", fake_deliver)
    monkeypatch.setattr(bot, "now", lambda: NIGHT)
    m = await receive(db, channel="whatsapp", external_id="77019990011", message_id="m-night-2", text="Салам", phone="+77019990011",
                      at=NIGHT - timedelta(seconds=90))
    await db.commit()
    await bot.tick(db)
    # a manager answers from the phone at night, then the client writes again: the bot keeps quiet
    db.add(ExternalMessage(conversation_id=m.conversation_id, at=NIGHT + timedelta(seconds=10), direction="out", kind="text",
                           text="Я менеджер", status="sent"))
    db.add(ExternalMessage(conversation_id=m.conversation_id, at=NIGHT + timedelta(seconds=20), direction="in", kind="text",
                           text="Понял", status="received", external_message_id="m-night-3"))
    from app.models import Conversation
    conv = await db.get(Conversation, m.conversation_id)
    conv.last_inbound_at = NIGHT + timedelta(seconds=20)
    await db.commit()
    monkeypatch.setattr(bot, "now", lambda: NIGHT + timedelta(seconds=60))
    await bot.tick(db)
    assert len(sent) == 1
    # off: nothing at all
    await client.put("/api/bot", headers=owner_h, json={**CFG, "mode": "off"})
    assert await bot.tick(db) == {}
