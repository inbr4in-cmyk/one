"""«Бот» (owner, 18.12.2026): settings, the school's instructions, a check chat and the night dialogs. Owner only (bot.view/edit)."""

import re
from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict
from app.core.ratelimit import hit
from app.core.schemas import In
from app.models import BotSession, Conversation, ExternalContact, Lead, Setting
from app.services import bot
from app.services.clock import now

router = APIRouter(tags=["bot"])
HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Channels(In):
    instagram: bool = True
    whatsapp: bool = True


class FaqItem(In):
    keys: str = Field(min_length=1, max_length=500)
    ru: str = Field(default="", max_length=2000)
    kk: str = Field(default="", max_length=2000)


class TaskRule(In):
    when: str = Field(min_length=3, max_length=300)
    to: Literal["teacher", "admin", "manager", "methodist"]


class BotIn(In):
    mode: Literal["off", "test", "on"]
    channels: Channels
    start: str
    end: str
    days: list[int] = Field(max_length=7)
    max_replies: int = Field(ge=1, le=60)
    delay: int = Field(ge=5, le=600)
    effort: Literal["low", "medium", "high"] = "medium"
    model: Literal["haiku", "sonnet", "opus"] = "haiku"
    prompt: str = Field(default="", max_length=40000)
    engine: Literal["faq", "ai"] = "faq"
    faq: list[FaqItem] = Field(default_factory=list, max_length=150)
    greet_ru: str = Field(default="", max_length=500)
    greet_kk: str = Field(default="", max_length=500)
    fallback_ru: str = Field(default="", max_length=1000)
    fallback_kk: str = Field(default="", max_length=1000)
    flow: bool = True
    only: str = Field(default="", max_length=1000)
    age_kids_ru: str = Field(default="", max_length=1500)
    age_kids_kk: str = Field(default="", max_length=1500)
    age_adult_ru: str = Field(default="", max_length=1500)
    age_adult_kk: str = Field(default="", max_length=1500)
    # owner 23.12.2026 (ТЗ «Г», «Е»): reminders and the survey, only to chats where the client wrote within 7 days
    reminders: bool = False
    self_book: bool = False  # owner 26.12.2026: off = the manager confirms the time the client chose
    remind_ru: str = Field(default="", max_length=1000)
    remind_kk: str = Field(default="", max_length=1000)
    survey_url: str = Field(default="", max_length=500)
    survey_ru: str = Field(default="", max_length=1000)
    survey_kk: str = Field(default="", max_length=1000)
    # «если … → задача кому»: the AI bot leaves a task when a rule fits
    task_rules: list[TaskRule] = Field(default_factory=list, max_length=30)


def _pairs(data: dict | None) -> list[dict]:
    return [{"label": bot.LABELS[k], "value": v} for k, v in (data or {}).items() if k in bot.LABELS and v]


async def _state(db) -> dict:
    cfg = await bot.config(db)
    await bot.load_key(db)
    t = now()
    return {"config": cfg, "key_ready": bot.key_ready(), "ready": bot.ready(cfg), "working_now": bot.working(cfg, t),
            "next_open": bot.next_open(cfg, t).isoformat(), "model": bot.MODELS.get(cfg.get("model"), bot.MODELS["haiku"])}


@router.get("/bot")
async def get_bot(db: DB, actor: Actor = require("bot", "view")) -> dict:
    return await _state(db)


@router.put("/bot")
async def put_bot(body: BotIn, db: DB, actor: Actor = require("bot", "edit")) -> dict:
    if not HM.match(body.start) or not HM.match(body.end) or body.start >= body.end:
        raise bad_request("Время работы: ЧЧ:ММ, начало раньше конца")
    if any(d < 0 or d > 6 for d in body.days):
        raise bad_request("Дни недели: 0–6")
    if any(not (f.ru.strip() or f.kk.strip()) for f in body.faq):
        raise bad_request("У каждого вопроса нужен ответ на русском или казахском")
    if body.mode == "on" and body.engine == "ai" and not body.prompt.strip():
        raise bad_request("Сначала заполните инструкцию бота")
    if body.mode == "on" and body.engine == "faq" and not body.faq and not (body.fallback_ru.strip() or body.fallback_kk.strip()):
        raise bad_request("Добавьте хотя бы один вопрос с ответом")
    v = body.model_dump()
    v["days"] = sorted(set(body.days))
    row = await db.scalar(select(Setting).where(Setting.key == bot.KEY))
    if row is None:
        row = Setting(key=bot.KEY, value={"v": v}, updated_by=actor.id)
        db.add(row)
    else:
        row.value, row.updated_by = {"v": v}, actor.id
    await write_audit(db, actor_id=actor.id, action="bot.settings", entity="setting", entity_id=None, branch_id=None, ip=actor.ip,
                      after={"mode": body.mode, "channels": body.channels.model_dump(), "start": body.start, "end": body.end})
    await db.commit()
    return await _state(db)


class TestMsg(In):
    role: Literal["in", "out"]
    text: str = Field(min_length=1, max_length=4000)


class TestIn(In):
    messages: list[TestMsg] = Field(min_length=1, max_length=40)


@router.post("/bot/test")
async def test_bot(body: TestIn, db: DB, actor: Actor = require("bot", "edit")) -> dict:
    """The check chat: the bot answers with the saved instructions, nothing is sent to anybody."""
    cfg = await bot.config(db)
    if cfg.get("engine") != "ai":
        hist = [(m.role, m.text) for m in body.messages]
        state: dict = {}
        replies = 0
        for i in range(1, len(hist)):  # replay the earlier turns so «already answered» works like at night
            if hist[i][0] == "out" and hist[i - 1][0] == "in":
                state.update(bot.faq_answer(cfg, hist[:i], state, replies)["data"])
                replies += 1
        res = bot.faq_answer(cfg, hist, state, replies)
        return {"text": res.get("text"), "data": _pairs(res.get("data")), "summary": res.get("summary"), "error": None}
    if not await bot.load_key(db):
        raise conflict("Ключ Claude API ещё не введён в Настройках")
    await hit(f"bot-test:{actor.id}", 60, 3600)
    if not (cfg.get("prompt") or "").strip():
        raise bad_request("Сначала заполните и сохраните инструкцию бота")
    try:
        res = await bot.answer(cfg, [(m.role, m.text) for m in body.messages], {}, db=db)
    except Exception as e:
        raise conflict(f"Claude API не ответил: {type(e).__name__}") from e
    return {"text": res.get("text"), "data": _pairs(res.get("data")), "summary": res.get("summary"), "error": res.get("error")}


@router.get("/bot/sessions")
async def sessions(db: DB, actor: Actor = require("bot", "view"), limit: int = 100) -> list[dict]:
    rows = list(await db.scalars(select(BotSession).order_by(BotSession.id.desc()).limit(min(max(limit, 1), 300))))
    out = []
    for s in rows:
        conv = await db.get(Conversation, s.conversation_id)
        contact = await db.get(ExternalContact, conv.contact_id) if conv else None
        lead = await db.get(Lead, s.lead_id) if s.lead_id else None
        out.append({"id": s.id, "conversation_id": s.conversation_id, "channel": conv.channel if conv else None,
                    "lead_id": s.lead_id, "name": (lead.full_name if lead else None) or (contact.display_name if contact else None),
                    "started_at": s.started_at.isoformat(), "last_at": s.last_at.isoformat() if s.last_at else None,
                    "replies": s.replies, "status": s.status, "summary": s.summary,
                    "data": _pairs(s.data), "task_id": s.task_id,
                    "error": bool(s.error)})
    return out
