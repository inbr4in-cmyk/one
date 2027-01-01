"""Live class quiz (owner, 28.11.2026): the teacher makes a quiz or takes a ready one and starts a game; students join
by a code from their cabinet and answer against the clock. Points for a right answer and for speed.

No timers on the server: the state is worked out from the moment the question was shown, on every reading."""

import secrets
from datetime import timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.deps import DB, Actor, CurrentActor, require_staff
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.schemas import In
from app.data.quizzes import SETS
from app.models import Quiz, QuizAnswer, QuizGame, QuizPlayer, QuizQuestion, User
from app.modules.portal.access import portal_student
from app.services.clock import now

router = APIRouter(tags=["quiz"])
READY = {s["code"]: s for s in SETS}
BASE, SPEED = 500, 500  # a right answer, plus up to this much for speed
OPEN = ("lobby", "question", "reveal")
STALE = timedelta(hours=6)  # a forgotten game frees its code


class QuestionIn(In):
    text: str = Field(min_length=1, max_length=300)
    options: list[str] = Field(min_length=2, max_length=4)
    correct: int = Field(ge=0, le=3)
    seconds: int = Field(default=20, ge=5, le=120)


class QuizIn(In):
    title: str = Field(min_length=1, max_length=160)
    topic: str | None = Field(default=None, max_length=80)
    questions: list[QuestionIn] = Field(min_length=1, max_length=60)


def _clean(qs: list[QuestionIn]) -> list[dict]:
    out = []
    for n, q in enumerate(qs, 1):
        options = [o.strip()[:120] for o in q.options]
        if any(not o for o in options) or len(set(options)) != len(options):
            raise bad_request(f"Вопрос {n}: варианты ответа должны быть заполнены и не повторяться")
        if q.correct >= len(options):
            raise bad_request(f"Вопрос {n}: отметьте правильный ответ")
        out.append({"text": q.text.strip(), "options": options, "correct": q.correct, "seconds": q.seconds})
    return out


def _ready_questions(code: str) -> list[dict]:
    return [{"text": t, "options": list(o), "correct": c, "seconds": 20} for t, o, c in READY[code]["questions"]]


async def _questions(db: DB, quiz_id: int) -> list[dict]:
    rows = await db.scalars(select(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id).order_by(QuizQuestion.pos, QuizQuestion.id))
    return [{"text": q.text, "options": q.options, "correct": q.correct, "seconds": q.seconds} for q in rows]


async def _quiz(db: DB, actor: Actor, quiz_id: int, edit: bool = False) -> Quiz:
    q = await db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.archived_at.is_(None)))
    if q is None:
        raise not_found("Квиз")
    if edit and q.owner_id != actor.id and not actor.can("roles", "manage"):
        raise forbidden("Изменять квиз может тот, кто его создал")
    return q


# ---------- the teacher's quizzes ----------
@router.get("/quizzes")
async def quizzes(db: DB, actor: Actor = require_staff()) -> dict:
    rows = (await db.execute(
        select(Quiz, User.full_name, func.count(QuizQuestion.id)).join(User, User.id == Quiz.owner_id)
        .outerjoin(QuizQuestion, QuizQuestion.quiz_id == Quiz.id).where(Quiz.archived_at.is_(None))
        .group_by(Quiz.id, User.full_name).order_by(Quiz.id.desc()))).all()
    return {"items": [{"id": q.id, "title": q.title, "topic": q.topic, "owner": name, "mine": q.owner_id == actor.id, "count": n}
                      for q, name, n in rows],
            "ready": [{"code": s["code"], "title": s["title"], "topic": s["topic"], "count": len(s["questions"])} for s in SETS]}


@router.get("/quizzes/ready/{code}")
async def ready(code: str, actor: Actor = require_staff()) -> dict:
    if code not in READY:
        raise not_found("Квиз")
    return {"code": code, "title": READY[code]["title"], "topic": READY[code]["topic"], "questions": _ready_questions(code)}


@router.get("/quizzes/{quiz_id}")
async def quiz(quiz_id: int, db: DB, actor: Actor = require_staff()) -> dict:
    q = await _quiz(db, actor, quiz_id)
    return {"id": q.id, "title": q.title, "topic": q.topic, "mine": q.owner_id == actor.id or actor.can("roles", "manage"),
            "questions": await _questions(db, q.id)}


async def _save(db: DB, q: Quiz, body: QuizIn) -> None:
    rows = _clean(body.questions)
    q.title, q.topic = body.title.strip(), (body.topic or "").strip() or None
    await db.flush()
    for old in await db.scalars(select(QuizQuestion).where(QuizQuestion.quiz_id == q.id)):
        await db.delete(old)
    for pos, r in enumerate(rows):
        db.add(QuizQuestion(quiz_id=q.id, pos=pos, **r))


@router.post("/quizzes", status_code=201)
async def create_quiz(body: QuizIn, db: DB, actor: Actor = require_staff()) -> dict:
    q = Quiz(title=body.title, owner_id=actor.id)
    db.add(q)
    await _save(db, q, body)
    await db.commit()
    return {"id": q.id}


@router.put("/quizzes/{quiz_id}")
async def update_quiz(quiz_id: int, body: QuizIn, db: DB, actor: Actor = require_staff()) -> dict:
    q = await _quiz(db, actor, quiz_id, edit=True)
    await _save(db, q, body)
    await db.commit()
    return {"id": q.id}


@router.delete("/quizzes/{quiz_id}", status_code=204)
async def delete_quiz(quiz_id: int, db: DB, actor: Actor = require_staff()) -> None:
    q = await _quiz(db, actor, quiz_id, edit=True)
    q.archived_at = now()  # played games keep their own copy of the questions
    await db.commit()


# ---------- a live game ----------
class GameIn(In):
    quiz_id: int | None = None
    ready: str | None = Field(default=None, max_length=40)


def _tick(g: QuizGame) -> None:
    """Time is up → the answer is shown, whoever reads the state first."""
    if g.status == "question" and g.q_started_at and now() >= g.q_started_at + timedelta(seconds=g.questions[g.q_index]["seconds"]):
        g.status = "reveal"


def _left_ms(g: QuizGame) -> int:
    if g.status != "question":
        return 0
    end = g.q_started_at + timedelta(seconds=g.questions[g.q_index]["seconds"])
    return max(0, int((end - now()).total_seconds() * 1000))


async def _board(db: DB, game_id: int) -> list[QuizPlayer]:
    return list(await db.scalars(select(QuizPlayer).where(QuizPlayer.game_id == game_id)
                                 .order_by(QuizPlayer.score.desc(), QuizPlayer.right.desc(), QuizPlayer.joined_at)))


async def _host_game(db: DB, actor: Actor, game_id: int, lock: bool = False) -> QuizGame:
    q = select(QuizGame).where(QuizGame.id == game_id)
    g = await db.scalar(q.with_for_update() if lock else q)
    if g is None or (g.host_id != actor.id and not actor.can("roles", "manage")):
        raise not_found("Игра")
    _tick(g)
    return g


async def _host_state(db: DB, g: QuizGame) -> dict:
    board = await _board(db, g.id)
    out = {"id": g.id, "title": g.title, "code": g.code, "status": g.status, "q_index": g.q_index, "total": len(g.questions),
           "left_ms": _left_ms(g), "players": [{"id": p.id, "name": p.name, "score": p.score, "right": p.right} for p in board]}
    if g.status in ("question", "reveal"):
        q = g.questions[g.q_index]
        rows = (await db.execute(select(QuizAnswer.choice, func.count()).where(
            QuizAnswer.game_id == g.id, QuizAnswer.q_index == g.q_index).group_by(QuizAnswer.choice))).all()
        counts = {c: n for c, n in rows}
        out["question"] = {"text": q["text"], "options": q["options"], "seconds": q["seconds"],
                           "correct": q["correct"] if g.status == "reveal" else None}
        out["answered"] = sum(counts.values())
        out["counts"] = [counts.get(i, 0) for i in range(len(q["options"]))] if g.status == "reveal" else None
    return out


@router.post("/quiz-games", status_code=201)
async def start_game(body: GameIn, db: DB, actor: Actor = require_staff()) -> dict:
    if body.quiz_id:
        q = await _quiz(db, actor, body.quiz_id)
        title, questions, quiz_id = q.title, await _questions(db, q.id), q.id
    elif body.ready in READY:
        title, questions, quiz_id = READY[body.ready]["title"], _ready_questions(body.ready), None
    else:
        raise bad_request("Выберите квиз")
    if not questions:
        raise bad_request("В квизе нет вопросов")
    for g in await db.scalars(select(QuizGame).where(QuizGame.status.in_(OPEN), QuizGame.created_at < now() - STALE)):
        g.status, g.finished_at = "finished", now()
    busy = set(await db.scalars(select(QuizGame.code).where(QuizGame.status.in_(OPEN))))
    code = next(c for c in (f"{secrets.randbelow(900000) + 100000}" for _ in range(1000)) if c not in busy)
    g = QuizGame(quiz_id=quiz_id, title=title, host_id=actor.id, code=code, status="lobby", questions=questions, created_at=now())
    db.add(g)
    await db.commit()
    return await _host_state(db, g)


@router.get("/quiz-games")
async def games(db: DB, actor: Actor = require_staff()) -> list[dict]:
    rows = (await db.execute(
        select(QuizGame, func.count(QuizPlayer.id)).outerjoin(QuizPlayer, QuizPlayer.game_id == QuizGame.id)
        .where(QuizGame.host_id == actor.id).group_by(QuizGame.id).order_by(QuizGame.id.desc()).limit(30))).all()
    return [{"id": g.id, "title": g.title, "status": g.status, "created_at": g.created_at, "players": n} for g, n in rows]


@router.get("/quiz-games/{game_id}")
async def host_state(game_id: int, db: DB, actor: Actor = require_staff()) -> dict:
    g = await _host_game(db, actor, game_id)
    out = await _host_state(db, g)
    await db.commit()
    return out


@router.post("/quiz-games/{game_id}/next")
async def next_step(game_id: int, db: DB, actor: Actor = require_staff()) -> dict:
    """lobby → first question → answer shown → next question … → finished."""
    g = await _host_game(db, actor, game_id, lock=True)
    if g.status == "finished":
        raise conflict("Игра уже закончена")
    if g.status == "question":
        g.status = "reveal"
    elif g.q_index + 1 < len(g.questions):
        if g.status == "lobby" and not await db.scalar(select(QuizPlayer.id).where(QuizPlayer.game_id == g.id).limit(1)):
            raise bad_request("Пока никто не вошёл в игру")
        g.status, g.q_index, g.q_started_at = "question", g.q_index + 1, now()
    else:
        g.status, g.finished_at = "finished", now()
    out = await _host_state(db, g)
    await db.commit()
    return out


@router.post("/quiz-games/{game_id}/finish")
async def finish_game(game_id: int, db: DB, actor: Actor = require_staff()) -> dict:
    g = await _host_game(db, actor, game_id, lock=True)
    if g.status != "finished":
        g.status, g.finished_at = "finished", now()
    out = await _host_state(db, g)
    await db.commit()
    return out


# ---------- the player ----------
class JoinIn(In):
    student_id: int
    code: str = Field(min_length=4, max_length=8)


@router.post("/portal/quiz/join")
async def join(body: JoinIn, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, body.student_id)
    g = await db.scalar(select(QuizGame).where(QuizGame.code == body.code.strip(), QuizGame.status.in_(OPEN)).order_by(QuizGame.id.desc()))
    if g is None:
        raise not_found("Игра с таким кодом")
    if not await db.scalar(select(QuizPlayer.id).where(QuizPlayer.game_id == g.id, QuizPlayer.student_id == s.id)):
        db.add(QuizPlayer(game_id=g.id, student_id=s.id, name=s.full_name[:80], joined_at=now()))
        try:
            await db.commit()
        except IntegrityError:  # two taps at once: the player is already in
            await db.rollback()
    return {"game_id": g.id}


async def _player(db: DB, actor, game_id: int, student_id: int, lock: bool = False) -> tuple[QuizGame, QuizPlayer]:
    s = await portal_student(db, actor, student_id)
    g = await db.get(QuizGame, game_id)
    q = select(QuizPlayer).where(QuizPlayer.game_id == game_id, QuizPlayer.student_id == s.id)
    p = await db.scalar(q.with_for_update() if lock else q)
    if g is None or p is None:
        raise not_found("Игра")
    _tick(g)
    return g, p


@router.get("/portal/quiz/games/{game_id}")
async def player_state(game_id: int, student_id: int, db: DB, actor: CurrentActor) -> dict:
    g, p = await _player(db, actor, game_id, student_id)
    board = await _board(db, g.id)
    out = {"id": g.id, "title": g.title, "status": g.status, "q_index": g.q_index, "total": len(g.questions), "left_ms": _left_ms(g),
           "players": len(board), "score": p.score, "right": p.right, "place": next(i for i, x in enumerate(board, 1) if x.id == p.id)}
    if g.status in ("question", "reveal"):
        q = g.questions[g.q_index]
        a = await db.scalar(select(QuizAnswer).where(QuizAnswer.player_id == p.id, QuizAnswer.q_index == g.q_index))
        # the right answer and the points only after the question is closed
        out["question"] = {"text": q["text"], "options": q["options"], "seconds": q["seconds"],
                           "correct": q["correct"] if g.status == "reveal" else None}
        out["choice"] = a.choice if a else None
        out["points"] = (a.points if a else 0) if g.status == "reveal" else None
    if g.status in ("reveal", "finished"):
        out["top"] = [{"name": x.name, "score": x.score, "me": x.id == p.id} for x in board[:5]]
    await db.commit()
    return out


class AnswerIn(In):
    student_id: int
    choice: int = Field(ge=0, le=3)


@router.post("/portal/quiz/games/{game_id}/answer")
async def answer(game_id: int, body: AnswerIn, db: DB, actor: CurrentActor) -> dict:
    g, p = await _player(db, actor, game_id, body.student_id, lock=True)
    if g.status != "question":
        raise conflict("Время на этот вопрос вышло")
    q = g.questions[g.q_index]
    if body.choice >= len(q["options"]):
        raise bad_request("Нет такого варианта")
    if await db.scalar(select(QuizAnswer.id).where(QuizAnswer.player_id == p.id, QuizAnswer.q_index == g.q_index)):
        raise conflict("Ответ уже принят")
    left, limit = _left_ms(g), q["seconds"] * 1000
    ok = body.choice == q["correct"]
    points = BASE + round(SPEED * left / limit) if ok else 0
    db.add(QuizAnswer(game_id=g.id, player_id=p.id, q_index=g.q_index, choice=body.choice, correct=ok, points=points, ms=limit - left))
    p.score += points
    p.right += int(ok)
    await db.commit()
    return {"accepted": True}
