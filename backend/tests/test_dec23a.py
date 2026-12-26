"""Owner, 23.12.2026 (ТЗ «Промпт и ТЗ бота One English»): the AI bot reads the platform, books trials, leaves tasks by the
school's rules; reminders only to chats where the client wrote; the «ИИ-помощник» page; the key kept encrypted."""
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import AuditLog, ExternalContact, Lead, LeadEvent, Lesson, Setting, Task, TaskAssignee
from app.modules.inbox.service import receive
from app.services import ai, bot, meta
from app.services import crm as crm_svc
from app.services.clock import SCHOOL_TZ, local, today
from tests.conftest import login, make_staff
from tests.test_core_learning import YANGI, _setup, _student


def _b(**kw):
    return SimpleNamespace(**kw)


def resp(*blocks, stop="end_turn"):
    return _b(content=list(blocks), stop_reason=stop, usage={"input_tokens": 3000, "output_tokens": 200, "cache_read_input_tokens": 1000})


def text(t):
    return _b(type="text", text=t)


def use(i, name, inp):
    return _b(type="tool_use", id=f"tu{i}", name=name, input=inp)


class Fake:
    """Answers with the scripted responses; keeps what the tools returned."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.beta = _b(messages=_b(create=self.create))

    async def create(self, **kw):
        self.calls.append(kw)
        step = self.script.pop(0)
        return step(kw) if callable(step) else step


def results(fake: Fake) -> list[str]:
    out = []
    for c in fake.calls:
        for m in c["messages"]:
            if isinstance(m.get("content"), list):
                out += [x["content"] for x in m["content"] if isinstance(x, dict) and x.get("type") == "tool_result"]
    return out


@pytest.fixture
def key_ok(monkeypatch):
    import anthropic

    class A:
        def __init__(self, api_key, **kw):
            self.models = _b(list=self._list)
            self.key = api_key

        async def _list(self, limit=1):
            if not self.key.startswith("sk-ant-good"):
                raise anthropic.AuthenticationError("bad", response=_b(status_code=401, request=None, headers={}), body=None)
            return []

    monkeypatch.setattr(anthropic, "AsyncAnthropic", A)


CFG = {"mode": "on", "channels": {"instagram": True, "whatsapp": True}, "start": "09:00", "end": "19:00", "days": [0, 1, 2, 3, 4, 5],
       "max_replies": 20, "delay": 5, "effort": "low", "prompt": "Скрипт школы ONE ENGLISH.", "engine": "ai", "model": "sonnet",
       "task_rules": [{"when": "вопрос про домашнее задание или оценки", "to": "teacher"}]}


async def test_key_is_kept_encrypted_and_owner_only(db, client, owner_h, key_ok):
    assert (await client.get("/api/ai/settings", headers=owner_h)).json()["key"]["set"] is False
    r = await client.put("/api/ai/key", headers=owner_h, json={"key": "not-a-key-at-all-1234567"})
    assert r.status_code == 400
    r = await client.put("/api/ai/key", headers=owner_h, json={"key": "sk-ant-wrong-1234567890"})
    assert r.status_code == 400 and "не принял" in r.text
    r = await client.put("/api/ai/key", headers=owner_h, json={"key": "sk-ant-good-1234567890ABCD"})
    assert r.status_code == 200 and r.json()["key"] == {"set": True, "where": "settings", "tail": "ABCD"}
    row = await db.scalar(select(Setting).where(Setting.key == "ai_key"))
    assert "sk-ant" not in str(row.value) and await ai.api_key(db) == "sk-ant-good-1234567890ABCD"
    # never through the general settings
    allset = (await client.get("/api/settings", headers=owner_h)).json()
    assert "ai_key" not in allset and "ai_usage" not in allset
    assert (await client.put("/api/settings/ai_key", headers=owner_h, json={"value": "x"})).status_code == 403
    audit = await db.scalar(select(AuditLog).where(AuditLog.action == "ai.key"))
    assert "sk-ant" not in str(audit.after)
    await make_staff(db, "branch_admin", [YANGI], "+77015560001")
    h = await login(client, "+77015560001")
    assert (await client.get("/api/ai/settings", headers=h)).status_code == 403
    assert (await client.put("/api/ai/key", headers=h, json={"key": "sk-ant-good-1234567890ABCD"})).status_code == 403
    r = await client.put("/api/ai/settings", headers=owner_h, json={"assistant_model": "haiku", "month_cap_usd": 15, "assistant_daily": 20})
    assert r.status_code == 200 and r.json()["config"]["month_cap_usd"] == 15
    assert (await client.delete("/api/ai/key", headers=owner_h)).json()["key"]["set"] is False


async def test_ai_bot_books_a_trial_and_answers_a_parent(db, client, owner_h, monkeypatch):
    await ai.set_key(db, "sk-ant-good-test", None)
    bid, teacher, room, g = await _setup(db, client, owner_h)
    admin = await make_staff(db, "branch_admin", [YANGI], "+77015560002", "Админ Янги")
    day = today() + timedelta(days=1)
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=datetime.combine(day, time(16, 0), tzinfo=SCHOOL_TZ),
                    ends_at=datetime.combine(day, time(17, 20), tzinfo=SCHOOL_TZ))
    db.add(lesson)
    await db.commit()
    assert (await client.put("/api/bot", headers=owner_h, json={**CFG, "self_book": True})).status_code == 200
    sent = []

    async def deliver(db_, conv, t):
        sent.append(t)
        return meta.SendResult(True, f"out-{len(sent)}")

    monkeypatch.setattr(bot, "_deliver", deliver)
    fake = Fake([
        resp(use(1, "save_client", {"name": "Аня", "age": "9 лет", "for_whom": "ребёнку", "summary": "Хочет на пробный для дочки 9 лет"}),
             use(2, "trial_slots", {"branch": "Янги", "days": 3}), stop="tool_use"),
        resp(use(3, "book_trial", {"lesson_id": lesson.id}), stop="tool_use"),
        resp(text("Готово! Записала вас на завтра в 16:00, филиал Янги шахар.")),
    ])

    async def client_(db_=None):
        return fake

    monkeypatch.setattr(bot, "_client", client_)
    night = datetime.combine(today(), time(23, 0), tzinfo=SCHOOL_TZ)
    monkeypatch.setattr(bot, "now", lambda: night)
    m = await receive(db, channel="whatsapp", external_id="77015569001", message_id="m-ai-1", text="Здравствуйте, хочу на пробный",
                      phone="+77015569001", at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1
    res = results(fake)
    assert f"lesson_id={lesson.id}:" in res[1] and res[2].startswith("Записан")
    contact = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == "77015569001"))
    lead = await db.get(Lead, contact.lead_id)
    booked = await crm_svc.stage_by_code(db, "main", "trial_booked")
    assert lead.trial_lesson_id == lesson.id and lead.stage_id == booked.id and lead.age == 9 and lead.full_name == "Аня"
    t = await db.scalar(select(Task).where(Task.auto_kind == "bot", Task.title.like("Пробный%")))
    assert t.title.startswith("Пробный") and admin.id in set(await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t.id)))
    system = fake.calls[0]["system"][1]["text"]
    assert "лид (уже писал" in system and "Правила задач" in system and fake.calls[0]["model"] == "claude-sonnet-5-5"
    assert await ai.spent(db) > 0
    assert sent == ["Готово! Записала вас на завтра в 16:00, филиал Янги шахар."] and m.conversation_id

    # a parent of a student: the cabinet, a task to the student's teacher by the school's rule
    s = await _student(db, client, owner_h, bid, "Ерлан Ученик", "+77051113344")
    assert (await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})).status_code == 201
    parent_phone = "+7705" + "+77051113344"[-7:-1] + "9"
    fake.script = [
        resp(use(4, "student_info", {}), use(5, "rule_task", {"rule": 1, "text": "Мама спрашивает про домашку Ерлана"}), stop="tool_use"),
        resp(text("Передала учителю, он ответит в рабочее время.")),
    ]
    await receive(db, channel="whatsapp", external_id=parent_phone.lstrip("+"), message_id="m-ai-2", text="Какое домашнее задание у сына?",
                  phone=parent_phone, at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1
    res = results(fake)
    assert any("Ерлан Ученик" in x and "осталось оплаченных уроков" in x for x in res)
    assert "родитель ученика" in fake.calls[-1]["system"][1]["text"]
    t2 = await db.scalar(select(Task).where(Task.title.like("Бот: вопрос про домашнее%")))
    assert set(await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t2.id))) == {teacher.id}

    # owner 26.12: a photo or a shared post alone gets an answer (greeting + what interests you); above the cap no AI
    fake.script = [resp(text("Здравствуйте! Подскажите, что вас интересует?"))]
    await receive(db, channel="instagram", external_id="ig-story-1", message_id="m-ai-3", text=None, kind="image",
                  name="Story", at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1 and "[фото]" in str(fake.calls[-1]["messages"])
    await ai.record(db, "claude-opus-5-5", {"output_tokens": 10_000_000}, "bot")
    await db.commit()
    assert await ai.over_cap(db)


async def test_reminder_only_to_who_wrote_and_not_at_night(db, client, owner_h, monkeypatch):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    sent = []

    async def deliver(db_, conv, t):
        sent.append(t)
        return meta.SendResult(True, f"r-{len(sent)}")

    monkeypatch.setattr(bot, "_deliver", deliver)
    day = today() + timedelta(days=1)
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=datetime.combine(day, time(17, 0), tzinfo=SCHOOL_TZ),
                    ends_at=datetime.combine(day, time(18, 20), tzinfo=SCHOOL_TZ))
    db.add(lesson)
    t = datetime.combine(day, time(14, 30), tzinfo=SCHOOL_TZ)  # 2.5 h before (owner 24.12: 3 h before)
    await receive(db, channel="whatsapp", external_id="77015569100", message_id="m-r-1", text="Хочу на пробный",
                      phone="+77015569100", at=t - timedelta(days=2))
    old = await receive(db, channel="whatsapp", external_id="77015569101", message_id="m-r-2", text="Хочу на пробный",
                        phone="+77015569101", at=t - timedelta(days=9))
    await receive(db, channel="instagram", external_id="ig-rem-1", message_id="m-r-3", text="Хочу на пробный", name="Инста",
                  at=t - timedelta(days=2))
    await db.flush()
    from app.models import Branch, Task

    b = await db.get(Branch, bid)
    b.address, b.gis_url = "ул. Рыскулова 72/8", "https://2gis.kz/shymkent/firm/1"
    booked = await crm_svc.stage_by_code(db, "main", "trial_booked")
    for ext in ("77015569100", "77015569101", "ig-rem-1"):
        c = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == ext))
        lead = await db.get(Lead, c.lead_id)
        lead.trial_lesson_id, lead.stage_id = lesson.id, booked.id
    await db.commit()
    cfg = {**bot.DEFAULT, **CFG, "reminders": True}
    night = datetime.combine(day, time(23, 0), tzinfo=SCHOOL_TZ) - timedelta(days=1)
    assert (await bot.reminders(db, cfg, night))["remind"] == 0  # quiet hours
    assert (await bot.reminders(db, cfg, t - timedelta(hours=1, minutes=30)))["remind"] == 0  # 4 h before: not yet
    r = await bot.reminders(db, cfg, t)
    assert r["remind"] == 1 and r["task"] == 1  # 9 days ago: nothing; Instagram after 24 h: a task to the admin
    assert sent[0].startswith("📌Школа английского языка One English") and "сегодня в 17:00" in sent[0]
    assert "Рыскулова 72/8" in sent[0] and "https://2gis.kz/shymkent/firm/1" in sent[0]
    assert await db.scalar(select(Task.id).where(Task.title.like("Напомнить о пробном%")))
    assert (await bot.reminders(db, cfg, t + timedelta(minutes=30)))["remind"] == 0  # once
    assert await db.scalar(select(LeadEvent.id).where(LeadEvent.meta["remind"].as_string() == f"trial:{lesson.id}"))
    assert bot._remind_at(datetime.combine(day, time(10, 0), tzinfo=SCHOOL_TZ)).hour == 21  # 05:00 → the evening before
    assert local(bot._remind_at(datetime.combine(day, time(10, 0), tzinfo=SCHOOL_TZ))).date() == day - timedelta(days=1)
    assert old.conversation_id


async def test_assistant_reads_in_the_askers_name(db, client, owner_h, monkeypatch):
    await ai.set_key(db, "sk-ant-good-test", None)
    await db.commit()
    fake = Fake([resp(use(1, "school_read", {"path": "/students", "params": {"q": "Ал"}}), stop="tool_use"),
                 resp(text("Найдено учеников: 0."))])

    async def client_(db_):
        return fake

    monkeypatch.setattr(ai, "client", client_)
    r = await client.post("/api/assistant/chat", headers=owner_h, json={"messages": [{"role": "user", "text": "Сколько учеников с именем Ал?"}]})
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "Найдено учеников: 0." and r.json()["reads"] == ["/students"] and r.json()["cost"] > 0
    assert '"items"' in results(fake)[0] or results(fake)[0].startswith("[") or "total" in results(fake)[0]
    assert await db.scalar(select(AuditLog.id).where(AuditLog.action == "assistant.read"))
    # no right → no page; above the cap → stop
    await make_staff(db, "teacher", [YANGI], "+77015560003")
    h = await login(client, "+77015560003")
    assert (await client.post("/api/assistant/chat", headers=h, json={"messages": [{"role": "user", "text": "?"}]})).status_code == 403
    await client.put("/api/ai/settings", headers=owner_h, json={"assistant_model": "sonnet", "month_cap_usd": 1, "assistant_daily": 20})
    await ai.record(db, "claude-opus-5-5", {"output_tokens": 100_000}, "assistant")
    await db.commit()
    r = await client.post("/api/assistant/chat", headers=owner_h, json={"messages": [{"role": "user", "text": "?"}]})
    assert r.status_code == 409 and "лимит" in r.text


async def test_skipped_chats_do_not_keep_new_clients_waiting(db, client, owner_h, monkeypatch):
    """Owner 23.12.2026: the bot answered in batches 1.5–3 h late: three old skipped chats stood at the head of the queue."""
    from tests.test_dec18g import FAQ

    assert (await client.put("/api/bot", headers=owner_h, json={**FAQ, "delay": 5})).status_code == 200
    night = datetime.combine(today(), time(23, 0), tzinfo=SCHOOL_TZ)
    monkeypatch.setattr(bot, "now", lambda: night)
    sent = []

    async def deliver(db_, conv, t):
        sent.append(t)
        return meta.SendResult(True, f"q-{len(sent)}")

    monkeypatch.setattr(bot, "_deliver", deliver)
    for i in range(4):  # a story reaction alone: the bot does not greet it
        await receive(db, channel="instagram", external_id=f"ig-st-{i}", message_id=f"m-st-{i}", text=None, kind="image",
                      name=f"Story {i}", at=night - timedelta(minutes=60 - i))
    await receive(db, channel="instagram", external_id="ig-new-1", message_id="m-new-1", text="Цена?", name="Новый",
                  at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db)).get("sent") == 1 and len(sent) == 1
    assert "sent" not in await bot.tick(db) and len(sent) == 1  # the skipped ones are not looked at again


async def test_sales_dashboard_shows_only_own_figures(db, client, owner_h):
    """Owner 24.12.2026: the sales dashboard is like the branch admin's, with the manager's own data only."""
    from tests.conftest import branch_id

    bid = await branch_id(db, YANGI)
    a = await make_staff(db, "sales", [YANGI], "+77015560011", "Менеджер А")
    b = await make_staff(db, "sales", [YANGI], "+77015560012", "Менеджер Б")
    ah, bh = await login(client, a.phone), await login(client, b.phone)
    for i in range(2):
        assert (await client.post("/api/crm/leads", headers=ah, json={"full_name": f"Лид А{i}", "phone": f"+7701556002{i}", "branch_id": bid})).status_code == 201
    assert (await client.post("/api/crm/leads", headers=bh, json={"full_name": "Лид Б", "phone": "+77015560029", "branch_id": bid})).status_code == 201
    d = (await client.get("/api/sales-dashboard", headers=ah)).json()
    keys = [c["key"] for c in d["cards"]]
    assert keys[:3] == ["trials", "plan", "crm"] and "overdue" in keys
    names = {r["name"] for r in d["lists"]["crm_all"]["rows"]}
    assert names == {"Лид А0", "Лид А1"} and "crm_managers" not in d["lists"]
    assert {r["key"] for r in d["lists"]["plan_week"]["rows"]} >= {"trial_booked", "sales"}
