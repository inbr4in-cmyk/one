"""Owner, 26.12.2026 (bot check of 24–25.12): the trial booking uses the same places as the list the bot offered (the
chosen lesson was cut out of a 12-line list and looked full), the bot never says «записал» without a saved booking,
the branch is asked first, one open task per client."""
from datetime import datetime, time, timedelta

from sqlalchemy import func, select

from app.models import ExternalContact, Lead, Lesson, Task
from app.modules.inbox.service import receive
from app.services import ai, bot, bot_tools, meta
from app.services.clock import SCHOOL_TZ, today
from tests.conftest import make_staff
from tests.test_core_learning import YANGI, _setup
from tests.test_dec23a import CFG, Fake, resp, results, text, use


async def _night(db, client, owner_h, monkeypatch, script, **cfg):
    await ai.set_key(db, "sk-ant-good-test", None)
    assert (await client.put("/api/bot", headers=owner_h, json={**CFG, **cfg})).status_code == 200
    sent = []

    async def deliver(db_, conv, t):
        sent.append(t)
        return meta.SendResult(True, f"o-{len(sent)}")

    monkeypatch.setattr(bot, "_deliver", deliver)
    fake = Fake(script)

    async def client_(db_=None):
        return fake

    monkeypatch.setattr(bot, "_client", client_)
    night = datetime.combine(today(), time(23, 0), tzinfo=SCHOOL_TZ)
    monkeypatch.setattr(bot, "now", lambda: night)
    return fake, sent, night


async def test_booking_a_lesson_beyond_the_first_twelve(db, client, owner_h, monkeypatch):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    await make_staff(db, "branch_admin", [YANGI], "+77015560102", "Админ")
    lessons = []
    for d in range(1, 7):  # 18 lessons in the week: the chosen one is the last
        for h in (10, 13, 16):
            day = today() + timedelta(days=d)
            ls = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                        starts_at=datetime.combine(day, time(h, 0), tzinfo=SCHOOL_TZ), ends_at=datetime.combine(day, time(h, 50), tzinfo=SCHOOL_TZ))
            db.add(ls)
            lessons.append(ls)
    await db.commit()
    last = lessons[-1]
    fake, sent, night = await _night(db, client, owner_h, monkeypatch, [
        resp(use(1, "trial_slots", {"days": 3}), stop="tool_use"),  # no branch from the client yet
        resp(use(2, "book_trial", {"lesson_id": last.id}), stop="tool_use"),
        resp(text("Записала вас!")),
    ], self_book=True)
    await receive(db, channel="whatsapp", external_id="77015569201", message_id="b-1", text="Хочу на пробный в субботу",
                  phone="+77015569201", at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1
    res = results(fake)
    assert res[0].startswith("Сначала спроси клиента, какой филиал")
    assert res[1].startswith("Записан"), res[1]
    contact = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == "77015569201"))
    assert (await db.get(Lead, contact.lead_id)).trial_lesson_id == last.id
    # the list does not count the lead itself as taking a place
    ctx = await bot_tools.who(db, contact)
    assert f"lesson_id={last.id}:" not in await bot_tools.trial_slots(db, ctx, {"branch": "Янги", "days": 2})
    assert await bot_tools.seats(db, last, await db.get(__import__("app.models", fromlist=["Group"]).Group, g["id"]), ctx.lead.id) >= 1


async def test_no_false_booking_and_one_task(db, client, owner_h, monkeypatch):
    await _setup(db, client, owner_h)
    await make_staff(db, "sales", [YANGI], "+77015560103", "Продажи")
    fake, sent, night = await _night(db, client, owner_h, monkeypatch, [
        resp(text("Отлично, записала вас на пятницу в 16:30!")),  # no book_trial: must not go out
        resp(use(1, "handoff", {"reason": "вопрос", "text": "Хочет пробный в пятницу 16:30"}), stop="tool_use"),
        resp(use(2, "handoff", {"reason": "вопрос", "text": "Ещё раз то же"}), stop="tool_use"),
        resp(text("Уточню время, менеджер подтвердит запись утром.")),
    ])
    await receive(db, channel="whatsapp", external_id="77015569202", message_id="f-1", text="Запишите на пятницу 16:30",
                  phone="+77015569202", at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1
    assert sent == ["Уточню время, менеджер подтвердит запись утром."]
    contact = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == "77015569202"))
    n = await db.scalar(select(func.count()).select_from(Task).where(Task.link_type == "lead", Task.link_id == contact.lead_id))
    assert n == 1
    t = await db.scalar(select(Task).where(Task.link_type == "lead", Task.link_id == contact.lead_id))
    assert "Ещё раз то же" in t.description
    # the morning summary goes into the same task
    await bot.morning(db, night + timedelta(hours=10), before=night + timedelta(hours=1))
    assert await db.scalar(select(func.count()).select_from(Task).where(Task.link_type == "lead", Task.link_id == contact.lead_id)) == 1


async def test_default_the_manager_confirms_the_chosen_time(db, client, owner_h, monkeypatch):
    """Owner 26.12.2026: the bot offers times; the client's choice goes to the manager, the bot books nobody."""
    bid, teacher, room, g = await _setup(db, client, owner_h)
    sales = await make_staff(db, "sales", [YANGI], "+77015560104", "Продажи")
    day = today() + timedelta(days=1)
    ls = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                starts_at=datetime.combine(day, time(16, 0), tzinfo=SCHOOL_TZ), ends_at=datetime.combine(day, time(16, 50), tzinfo=SCHOOL_TZ))
    db.add(ls)
    await db.commit()
    fake, sent, night = await _night(db, client, owner_h, monkeypatch, [
        resp(use(1, "book_trial", {"lesson_id": ls.id}), stop="tool_use"),
        resp(use(2, "trial_request", {"lesson_id": ls.id}), stop="tool_use"),
        resp(text("Хорошо! Менеджер напишет вам утром и подтвердит время.")),
    ])
    assert "book_trial" not in [x["name"] for x in bot_tools.tools_for(await bot.config(db))]
    await receive(db, channel="whatsapp", external_id="77015569203", message_id="d-1", text="Давайте завтра в 16:00",
                  phone="+77015569203", at=night - timedelta(seconds=30))
    await db.commit()
    assert (await bot.tick(db))["sent"] == 1
    res = results(fake)
    assert res[0].startswith("Записывать сам бот не может") and res[1].startswith("Передано менеджеру")
    contact = await db.scalar(select(ExternalContact).where(ExternalContact.external_id == "77015569203"))
    lead = await db.get(Lead, contact.lead_id)
    assert lead.trial_lesson_id is None
    t = await db.scalar(select(Task).where(Task.link_type == "lead", Task.link_id == lead.id))
    assert t.title.startswith("Записать на пробный") and "16:00" in t.title
    from app.models import TaskAssignee
    assert sales.id in set(await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t.id)))
