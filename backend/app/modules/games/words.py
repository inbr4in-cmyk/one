"""Word games of the student cabinet (owner, 28.11.2026): «Собери слово», «Найди пару», «Поиск слов», «Слово дня».
The words of a round stay on the server and every answer is checked here; coins are given here too, with a daily cap."""

import random
from datetime import time, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select

from app.core.deps import DB, CurrentActor
from app.core.errors import bad_request, conflict, not_found
from app.core.schemas import In
from app.data.words import WORDS
from app.models import CoinEntry, GameRound, Level, Student
from app.modules.portal.access import portal_student
from app.services import coins as coin_svc
from app.services.clock import at_local, now, today
from app.services.values import setting

router = APIRouter(prefix="/portal/games", tags=["games"])
GAMES = ("scramble", "pairs", "search", "daily")
RULES = {"round": 1, "daily": 2, "per_day": 5}  # coins; «games» in settings overrides
ROUND_MINUTES = 30
SIZE = 7  # the letter grid of «Поиск слов»
ALPHABET = "abcdefghijklmnopqrstuvwxyz"


async def rules(db: DB) -> dict:
    return {**RULES, **{k: int(v) for k, v in (await setting(db, "games") or {}).items() if k in RULES}}


async def tier(db: DB, s: Student) -> int:
    """Words by the student's level: the lower third of the school's levels is tier 1, the top third is tier 3."""
    level = await db.get(Level, s.level_id) if s.level_id else None
    if level is None or level.is_kids:
        return 1
    orders = sorted(set(await db.scalars(select(Level.order).where(Level.archived_at.is_(None), Level.is_kids.is_(False)))))
    if len(orders) < 2 or level.order not in orders:
        return 1
    return min(3, 1 + orders.index(level.order) * 3 // len(orders))


def pick(t: int, n: int, rnd: random.Random, topic: str | None = None, lo: int = 3, hi: int = 12) -> list[dict]:
    pool = [w for w in WORDS if w["tier"] <= t and lo <= len(w["en"]) <= hi and (topic is None or w["topic"] == topic)]
    own = [w for w in pool if w["tier"] == t]
    rnd.shuffle(own)
    rest = [w for w in pool if w["tier"] != t]
    rnd.shuffle(rest)
    return (own + rest)[:n]  # the student's own tier first, easier words fill the rest


def shuffled(word: str, rnd: random.Random) -> list[str]:
    letters = list(word)
    for _ in range(8):
        rnd.shuffle(letters)
        if "".join(letters) != word:
            break
    return letters


def grid(words: list[str], rnd: random.Random) -> list[str] | None:
    """Words go left→right or top→down; shared cells must hold the same letter."""
    cells: list[list[str]] = [[""] * SIZE for _ in range(SIZE)]
    for w in sorted(words, key=len, reverse=True):
        for _ in range(200):
            down = rnd.random() < 0.5
            r = rnd.randrange(SIZE - (len(w) - 1 if down else 0))
            c = rnd.randrange(SIZE - (0 if down else len(w) - 1))
            at = [(r + i, c) if down else (r, c + i) for i in range(len(w))]
            if all(cells[y][x] in ("", ch) for (y, x), ch in zip(at, w)):
                for (y, x), ch in zip(at, w):
                    cells[y][x] = ch
                break
        else:
            return None
    return ["".join(ch or rnd.choice(ALPHABET) for ch in row) for row in cells]


async def earned_today(db: DB, student_id: int) -> int:
    return int(await db.scalar(select(func.coalesce(func.sum(CoinEntry.delta), 0)).where(
        CoinEntry.student_id == student_id, CoinEntry.kind == "game", CoinEntry.at >= at_local(today(), time(0)))))


async def daily_round(db: DB, student_id: int) -> GameRound | None:
    return await db.scalar(select(GameRound).where(GameRound.student_id == student_id, GameRound.game == "daily",
                                                   GameRound.started_at >= at_local(today(), time(0))).order_by(GameRound.id.desc()))


@router.get("/{student_id}")
async def hub(student_id: int, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id)
    r = await rules(db)
    d = await daily_round(db, s.id)
    return {"coins": await coin_svc.balance(db, s.id), "earned_today": await earned_today(db, s.id), "per_day": r["per_day"],
            "reward": {"scramble": r["round"], "pairs": r["round"], "search": r["round"], "daily": r["daily"]},
            "daily_done": bool(d and d.finished_at)}


class StartIn(In):
    game: str = Field(pattern="^(scramble|pairs|search|daily)$")


def view(g: GameRound) -> dict:
    """What the player may see: never the answers that are still to be found."""
    p = g.payload
    out = {"id": g.id, "game": g.game, "total": g.total, "correct": g.correct, "finished": g.finished_at is not None}
    if g.game in ("scramble", "daily"):
        out["items"] = [{"ru": w["ru"], "letters": w["letters"], "done": w.get("done"), "answer": w["en"] if w.get("done") is not None else None}
                        for w in p["words"]]
        out["tries_left"] = p.get("tries")
    elif g.game == "pairs":
        out["left"], out["right"], out["found"], out["mistakes"] = p["left"], p["right"], p["found"], p["mistakes"]
    else:
        out["topic"], out["grid"], out["words"], out["found"] = p["topic"], p["grid"], [w["en"] for w in p["words"]], p["found"]
    return out


@router.post("/{student_id}/rounds", status_code=201)
async def start(student_id: int, body: StartIn, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id)
    t, rnd = await tier(db, s), random.Random()
    if body.game == "daily":
        old = await daily_round(db, s.id)
        if old is not None:
            return view(old)  # one riddle a day: the same one is shown again
        # the same word for everyone of a tier on a day, a harder one than usual
        w = pick(min(3, t + 1), 400, random.Random(f"{today()}:{t}"), lo=5)[0]
        payload, total = {"words": [{**w, "letters": shuffled(w["en"], rnd)}], "tries": 3}, 1
    elif body.game == "scramble":
        ws = pick(t, 10, rnd, hi=9)
        payload, total = {"words": [{**w, "letters": shuffled(w["en"], rnd)} for w in ws]}, len(ws)
    elif body.game == "pairs":
        ws = pick(t, 6, rnd)
        left, right = [w["en"] for w in ws], [w["ru"] for w in ws]
        rnd.shuffle(left)
        rnd.shuffle(right)
        payload, total = {"words": ws, "left": left, "right": right, "found": [], "mistakes": 0}, len(ws)
    else:
        for _ in range(30):
            topic = rnd.choice(sorted({w["topic"] for w in WORDS}))
            ws = pick(t, 5, rnd, topic=topic, hi=SIZE)
            g = grid([w["en"] for w in ws], rnd) if len(ws) == 5 else None
            if g:
                break
        else:
            raise conflict("Не получилось собрать поле, попробуйте ещё раз")
        payload, total = {"words": ws, "topic": topic, "grid": g, "found": []}, len(ws)
    g = GameRound(student_id=s.id, game=body.game, started_at=now(), payload=payload, total=total)
    db.add(g)
    await db.commit()
    return view(g)


class CheckIn(In):
    i: int | None = Field(default=None, ge=0, le=20)
    answer: str | None = Field(default=None, max_length=40)
    en: str | None = Field(default=None, max_length=40)
    ru: str | None = Field(default=None, max_length=60)
    cells: list[tuple[int, int]] | None = Field(default=None, max_length=SIZE)


async def _round(db: DB, actor, round_id: int) -> tuple[GameRound, Student]:
    g = await db.scalar(select(GameRound).where(GameRound.id == round_id).with_for_update())
    if g is None:
        raise not_found("Раунд")
    s = await portal_student(db, actor, g.student_id)
    if g.finished_at is not None:
        raise conflict("Раунд уже закончен")
    if now() - g.started_at > timedelta(minutes=ROUND_MINUTES):
        raise conflict("Время раунда вышло, начните новый")
    return g, s


@router.post("/rounds/{round_id}/check")
async def check(round_id: int, body: CheckIn, db: DB, actor: CurrentActor) -> dict:
    g, _ = await _round(db, actor, round_id)
    p = dict(g.payload)
    ok = False
    if g.game in ("scramble", "daily"):
        i = body.i or 0
        if i >= len(p["words"]) or body.answer is None:
            raise bad_request("Нет ответа")
        w = dict(p["words"][i])
        if w.get("done") is not None:
            raise conflict("На это слово уже ответили")
        ok = body.answer.strip().lower() == w["en"]
        if g.game == "daily" and not ok:
            p["tries"] = max(0, p["tries"] - 1)
            if p["tries"] > 0:  # the riddle of the day has three tries
                g.payload = p
                await db.commit()
                return {"ok": False, **view(g)}
        w["done"] = ok
        p["words"] = [w if k == i else x for k, x in enumerate(p["words"])]
    elif g.game == "pairs":
        pair = next((w for w in p["words"] if w["en"] == body.en), None)
        if pair is None or body.ru not in p["right"] or body.en in p["found"]:
            raise bad_request("Нет такой пары")
        ok = pair["ru"] == body.ru
        if ok:
            p["found"] = [*p["found"], body.en]
        else:
            p["mistakes"] += 1
    else:
        cells = body.cells or []
        line = len(cells) >= 2 and all(0 <= r < SIZE and 0 <= c < SIZE for r, c in cells) and (
            all(r == cells[0][0] and c == cells[0][1] + k for k, (r, c) in enumerate(cells))
            or all(c == cells[0][1] and r == cells[0][0] + k for k, (r, c) in enumerate(cells)))
        word = "".join(p["grid"][r][c] for r, c in cells) if line else ""
        ok = any(w["en"] == word for w in p["words"]) and word not in p["found"]
        if ok:
            p["found"] = [*p["found"], word]
    g.payload = p
    if ok:
        g.correct += 1
    await db.commit()
    return {"ok": ok, **view(g)}


def won(g: GameRound) -> bool:
    if g.game == "scramble":
        return g.total > 0 and g.correct * 10 >= g.total * 8  # eight of ten
    return g.total > 0 and g.correct == g.total


@router.post("/rounds/{round_id}/finish")
async def finish(round_id: int, db: DB, actor: CurrentActor) -> dict:
    g, s = await _round(db, actor, round_id)
    await db.scalar(select(Student.id).where(Student.id == s.id).with_for_update())  # one award at a time per student
    r = await rules(db)
    g.finished_at, g.won = now(), won(g)
    before = await earned_today(db, s.id)
    if g.won:
        g.coins = max(0, min(r["daily"] if g.game == "daily" else r["round"], r["per_day"] - before))
        if g.coins:
            db.add(CoinEntry(student_id=s.id, at=now(), kind="game", delta=g.coins, reason="Игра со словами",
                             ref_type="game_round", ref_id=g.id))
    await db.commit()
    return {"won": g.won, "coins": g.coins, "correct": g.correct, "total": g.total,
            "seconds": int((g.finished_at - g.started_at).total_seconds()), "earned_today": before + g.coins,
            "per_day": r["per_day"], "balance": await coin_svc.balance(db, s.id),
            "answers": [w["en"] for w in g.payload["words"]]}
