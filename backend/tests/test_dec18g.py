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
       "max_replies": 20, "delay": 20, "effort": "low", "prompt": "Школа ONE ENGLISH. 1 месяц — 33 500 тг.", "engine": "ai"}
FAQ = {**CFG, "engine": "faq", "prompt": "", "greet_ru": "Здравствуйте!", "greet_kk": "Сәлеметсіз бе!",
       "fallback_ru": "Менеджер ответит утром.", "fallback_kk": "Менеджер таңертең жауап береді.",
       "faq": [{"keys": "цен, стои, баға, қанша", "ru": "1 месяц — 33 500 тг.", "kk": "1 ай — 33 500 тг."},
               {"keys": "адрес, мекенжай", "ru": "Рыскулова 72/8.", "kk": ""},
               {"keys": "ielts+цен, ielts+стои, айелтс+баға", "ru": "IELTS — 50 000 тг.", "kk": "IELTS — 50 000 тг."}]}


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

    async def fake_answer(cfg, history, known, t=None, **kw):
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
    assert rows[0]["task_id"] == task.id and {"label": "Имя", "value": "Аня"} in rows[0]["data"]


async def test_staff_answer_stops_and_off_mode(db, client, owner_h, monkeypatch):
    await client.put("/api/bot", headers=owner_h, json=CFG)
    monkeypatch.setattr(bot, "key_ready", lambda: True)
    sent = []

    async def fake_answer(cfg, history, known, t=None, **kw):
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


def test_faq_free_mode():
    cfg = {**bot.DEFAULT, **FAQ, "flow": False}
    r = bot.faq_answer(cfg, [("in", "Здравствуйте, какая цена? мой номер 8 701 555 12 34")])
    assert r["text"] == "Здравствуйте!\n1 месяц — 33 500 тг." and r["data"]["phone"] == "87015551234"
    r2 = bot.faq_answer(cfg, [("in", "цена"), ("out", "…"), ("in", "Бағасы қанша? мекенжай?")], r["data"], 1)
    assert r2["text"] == "Рыскулова 72/8."  # the price was already answered, the address has no kk text → ru
    r3 = bot.faq_answer(cfg, [("in", "сәлем, балама курс керек")], {}, 0)
    assert r3["text"] == "Сәлеметсіз бе!\nМенеджер таңертең жауап береді." and r3["data"]["_fb"]
    assert bot.faq_answer(cfg, [("in", "ещё вопрос")], r3["data"], 1)["text"] is None  # the fallback goes once
    # the more exact answer wins: «IELTS + цена» is the IELTS price, not the general one
    assert bot.faq_answer(cfg, [("in", "сколько стоит IELTS?")], {}, 1)["text"] == "IELTS — 50 000 тг."
    assert bot.ready(cfg) and not bot.ready({**cfg, "engine": "ai", "prompt": ""})


async def test_faq_settings_and_check_chat(client, owner_h):
    assert (await client.put("/api/bot", headers=owner_h, json={**FAQ, "faq": [{"keys": "x", "ru": "", "kk": ""}]})).status_code == 400
    r = await client.put("/api/bot", headers=owner_h, json=FAQ)
    assert r.status_code == 200 and r.json()["ready"] is True
    r = await client.post("/api/bot/test", headers=owner_h, json={"messages": [{"role": "in", "text": "Сколько стоит?"}]})
    assert r.status_code == 200 and "33 500" in r.json()["text"] and "для вас или для ребёнка" in r.json()["text"]


def test_questionnaire_remembers_and_follows():
    cfg = {**bot.DEFAULT, **FAQ, "age_kids_ru": "Дети 7–12 лет: 09:00, 10:30, 16:30.", "age_adult_ru": "Взрослые: 09:00, 15:00."}
    h: list = []
    st: dict = {}
    n = 0

    def say(msg):
        nonlocal st, n
        h.append(("in", msg))
        r = bot.faq_answer(cfg, h, st, n)
        st = {**st, **r["data"]}
        n += 1
        h.append(("out", r["text"] or ""))
        return r

    r = say("Здравствуйте, сколько стоит?")
    assert "33 500" in r["text"] and r["text"].endswith("для вас или для ребёнка?")
    assert say("для сына")["text"] == "Как зовут ребёнка?"
    r = say("Алихан")
    assert r["text"] == "Записала: Алихан.\n\nСколько лет ребёнку?" and st["name"] == "Алихан"
    r = say("9 лет")
    assert "Дети 7–12 лет" in r["text"] and "Какой филиал" in r["text"]
    assert "В какие дни" in say("Север")["text"] and st["branch"] == "Север"
    assert "номер телефона" in say("пн ср пт после 16")["text"]
    r = say("+7 701 222 33 44")
    assert r["text"].startswith("Алихан, данные записала") and st["phone"] == "+77012223344" and st["_done"]
    assert "Возраст: 9" in r["summary"] and "Филиал: Север" in r["summary"]
    # a Kazakh client, an adult; a WhatsApp number is already known → no phone question
    st2 = {"phone": "+77011112233"}
    r = bot.faq_answer(cfg, [("in", "Сәлем, өзіме курс керек")], st2, 0)
    assert r["text"].endswith("Есіміңіз кім?") and r["data"]["for_whom"] == "себе"
    r = bot.faq_answer(cfg, [("in", "Хочу записать дочку 8 лет в Янги шахар")], {}, 0)
    assert r["data"]["for_whom"] == "ребёнку" and r["data"]["age"] == "8" and r["data"]["branch"] == "Янги шахар"
    assert "Дети 7–12 лет" in r["text"] and r["text"].endswith("Как зовут ребёнка?")


async def test_test_contacts_only(db, client, owner_h, monkeypatch):
    """Owner 18.12 20:56: while testing, the bot answers only the test contacts, at any time."""
    assert bot._only({"only": "8 708 000 11 22, @Test.User; +7 701 999 00 12"}) == ({"7080001122", "7019990012"}, {"test.user"})
    await client.put("/api/bot", headers=owner_h, json={**FAQ, "flow": False, "only": "87080001122, test.user"})
    sent = []

    async def fake_deliver(db_, conv, text):
        sent.append(conv.id)
        return meta.SendResult(True, f"bot-only-{len(sent)}")

    monkeypatch.setattr(bot, "_deliver", fake_deliver)
    day = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)  # 11:00 Friday: working hours
    monkeypatch.setattr(bot, "now", lambda: day)
    mine = await receive(db, channel="whatsapp", external_id="77080001122", message_id="m-only-1", text="Цена?",
                         phone="+77080001122", at=day - timedelta(seconds=60))
    other = await receive(db, channel="whatsapp", external_id="77019990013", message_id="m-only-2", text="Цена?",
                          phone="+77019990013", at=day - timedelta(seconds=60))
    await db.commit()
    r = await bot.tick(db)
    assert r.get("sent") == 1 and sent == [mine.conversation_id]
    assert other.conversation_id not in sent
    assert await db.scalar(select(BotSession.id).where(BotSession.conversation_id == other.conversation_id)) is None
    # empty list: back to normal, working hours belong to the managers
    await client.put("/api/bot", headers=owner_h, json={**FAQ, "flow": False, "only": ""})
    assert await bot.tick(db) == {}


def test_stop_and_kazakh_in_russian_letters():
    cfg = {**bot.DEFAULT, **FAQ, "faq": [*FAQ["faq"], {"keys": "не надо, керек емес", "ru": "Хорошо, не беспокоим.", "kk": "Жарайды, мазаламаймыз."}]}
    r = bot.faq_answer(cfg, [("in", "керек емес")], {}, 1)
    assert r["text"] == "Жарайды, мазаламаймыз." and r["data"]["_stop"]
    assert bot.faq_answer(cfg, [("in", "керек емес"), ("out", "x"), ("in", "сколько стоит?")], r["data"], 2)["text"] is None
    assert "өзіңізге" in bot.faq_answer(cfg, [("in", "канша турады")], {}, 1)["text"]  # Kazakh without Kazakh letters
    assert "Подскажите" not in (bot.faq_answer(cfg, [("in", "не надо")], {}, 1)["text"] or "")


def test_thanks_alone_gets_no_answer():
    cfg = {**bot.DEFAULT, **FAQ}
    assert bot.faq_answer(cfg, [("in", "Рахмет!")], {}, 0)["text"] is None
    assert bot.faq_answer(cfg, [("in", "спасибо, а сколько стоит?")], {}, 1)["text"]


def test_language_is_remembered():
    cfg = {**bot.DEFAULT, **FAQ, "flow": True}
    s: dict = {}
    h = [("in", "сәлем, маған керек")]
    r = bot.faq_answer(cfg, h, s, 0)
    s.update(r["data"])
    assert s["_lang"] == "kk" and s["_ask"] == "name"
    h += [("out", r["text"]), ("in", "Асилбек")]
    r = bot.faq_answer(cfg, h, s, 1)
    s.update(r["data"])
    assert r["data"]["_lang"] == "kk" and "Асилбек" in r["text"] and "жас" in r["text"].lower()
    h += [("out", r["text"]), ("in", "25")]
    r = bot.faq_answer(cfg, h, s, 2)
    assert r["data"]["_lang"] == "kk"
    h += [("out", r["text"]), ("in", "а сколько стоит?")]
    assert bot.faq_answer(cfg, h, {**s, **r["data"]}, 3)["data"]["_lang"] == "ru"
