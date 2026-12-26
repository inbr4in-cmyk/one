"""Tests for the staff in «Обучение» (owner, 10.12.2026). The admin (training.edit) builds a test and picks the roles
that see and take it. Choice questions are counted at once; written tasks are checked by the admin by hand. The key
and the checker's rubric never leave the server for the one who takes the test."""

import random
import secrets
from datetime import timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.schemas import In
from app.models import StaffTest, StaffTestAttempt, User, UserBranch
from app.services.clock import now

router = APIRouter(tags=["staff-tests"])
EDIT = ("training", "edit")
GRACE = timedelta(seconds=45)  # the page sends the last answers a moment after the clock runs out


class QuestionIn(In):
    id: str | None = Field(default=None, max_length=24)
    kind: str = Field(default="single", pattern="^(single|text)$")
    text: str = Field(min_length=1, max_length=4000)
    options: list[str] = Field(default_factory=list, max_length=8)
    correct: int | None = Field(default=None, ge=0, le=7)
    points: int = Field(default=1, ge=1, le=100)
    rubric: str | None = Field(default=None, max_length=4000)


class VariantIn(In):
    name: str = Field(default="", max_length=40)
    questions: list[QuestionIn] = Field(min_length=1, max_length=200)


class TestIn(In):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=8000)
    scale: str | None = Field(default=None, max_length=4000)
    role_codes: list[str] = Field(default_factory=list, max_length=50)
    minutes: int | None = Field(default=None, ge=1, le=600)
    is_published: bool = False
    variants: list[VariantIn] = Field(min_length=1, max_length=12)


def clean(variants: list[dict]) -> list[dict]:
    """Checks the questions and gives every one an id that is unique in the test."""
    seen: set[str] = set()
    out = []
    for vi, v in enumerate(variants):
        qs = []
        for n, q in enumerate(v["questions"], 1):
            where = f"{v.get('name') or f'Вариант {vi + 1}'}, вопрос {n}"
            q = dict(q)
            q["options"] = [o.strip() for o in q.get("options") or [] if o and o.strip()]
            if q["kind"] == "single":
                if len(q["options"]) < 2:
                    raise bad_request(f"{where}: нужно не меньше двух вариантов ответа")
                if q.get("correct") is None or q["correct"] >= len(q["options"]):
                    raise bad_request(f"{where}: отметьте правильный ответ")
            else:
                q["options"], q["correct"] = [], None
            qid = q.get("id")
            if not qid or qid in seen:
                qid = secrets.token_hex(4)
            seen.add(qid)
            qs.append({"id": qid, "kind": q["kind"], "text": q["text"].strip(), "options": q["options"],
                       "correct": q["correct"], "points": q["points"], "rubric": (q.get("rubric") or "").strip() or None})
        out.append({"name": (v.get("name") or "").strip(), "questions": qs})
    return out


def top(v: dict) -> int:
    return sum(q["points"] for q in v["questions"])


def _for_me(actor: Actor, t: StaffTest) -> bool:
    return actor.can(*EDIT) or (t.is_published and (not t.role_codes or bool(set(t.role_codes) & actor.role_codes)))


def settle(t: StaffTest, a: StaffTestAttempt) -> None:
    """The attempt is over: the choice questions are counted; written tasks wait for the checker."""
    v = t.variants[a.variant]
    a.auto_score = sum(q["points"] for q in v["questions"] if q["kind"] == "single" and a.answers.get(q["id"]) == q["correct"])
    a.max_score = top(v)
    a.finished_at = a.finished_at or now()
    if any(q["kind"] == "text" for q in v["questions"]):
        a.status, a.score = "needs_review", None
    else:
        a.status, a.score = "done", a.auto_score


async def expire(db: DB, t: StaffTest, a: StaffTestAttempt) -> None:
    """Time ran out and the page was closed: the attempt ends with what was answered."""
    if a.status == "in_progress" and a.deadline and now() > a.deadline + GRACE:
        a.finished_at = a.deadline
        settle(t, a)
        await db.commit()


def _mine(t: StaffTest, a: StaffTestAttempt | None) -> dict | None:
    if a is None:
        return None
    return {"id": a.id, "status": a.status, "score": a.score if a.status == "done" else None, "max_score": a.max_score,
            "finished_at": a.finished_at, "comment": a.comment if a.status == "done" else None, "retake": a.retake}


def _head(t: StaffTest) -> dict:
    return {"id": t.id, "title": t.title, "description": t.description, "scale": t.scale, "role_codes": t.role_codes or [],
            "minutes": t.minutes, "is_published": t.is_published, "variants": len(t.variants),
            "questions": len(t.variants[0]["questions"]) if t.variants else 0, "max_score": top(t.variants[0]) if t.variants else 0}


async def _last(db: DB, test_id: int, user_id: int) -> StaffTestAttempt | None:
    return await db.scalar(select(StaffTestAttempt).where(StaffTestAttempt.test_id == test_id, StaffTestAttempt.user_id == user_id)
                           .order_by(StaffTestAttempt.id.desc()).limit(1))


@router.get("/training/tests")
async def tests(db: DB, actor: Actor = require("training", "view")) -> dict:
    editor = actor.can(*EDIT)
    rows = [t for t in await db.scalars(select(StaffTest).where(StaffTest.archived_at.is_(None)).order_by(StaffTest.id)) if _for_me(actor, t)]
    out = []
    for t in rows:
        a = await _last(db, t.id, actor.id)
        if a:
            await expire(db, t, a)
        item = {**_head(t), "mine": _mine(t, a), "can_start": a is None or a.status == "in_progress" or a.retake}
        if editor:
            n = dict((await db.execute(select(StaffTestAttempt.status, func.count()).where(StaffTestAttempt.test_id == t.id)
                                       .group_by(StaffTestAttempt.status))).all())
            item["taken"] = n.get("done", 0) + n.get("needs_review", 0)
            item["to_review"] = n.get("needs_review", 0)
        out.append(item)
    return {"items": out, "can_edit": editor, "can_results": editor or actor.can("training", "progress")}


async def _test(db: DB, test_id: int) -> StaffTest:
    t = await db.get(StaffTest, test_id)
    if t is None or t.archived_at is not None:
        raise not_found("Тест")
    return t


@router.post("/training/tests", status_code=201)
async def create_test(body: TestIn, db: DB, actor: Actor = require(*EDIT)) -> dict:
    data = body.model_dump()
    t = StaffTest(**{**data, "variants": clean(data["variants"])}, created_by=actor.id)
    db.add(t)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="training.test_create", entity="staff_test", entity_id=t.id, ip=actor.ip, note=t.title)
    await db.commit()
    return {"id": t.id}


@router.get("/training/tests/{test_id}")
async def test_full(test_id: int, db: DB, actor: Actor = require(*EDIT)) -> dict:
    """The whole test with the key: for the one who builds it."""
    t = await _test(db, test_id)
    taken = await db.scalar(select(func.count()).select_from(StaffTestAttempt).where(StaffTestAttempt.test_id == t.id))
    return {**_head(t), "variants": t.variants, "taken": taken}


@router.put("/training/tests/{test_id}")
async def update_test(test_id: int, body: TestIn, db: DB, actor: Actor = require(*EDIT)) -> dict:
    t = await _test(db, test_id)
    data = body.model_dump()
    new = clean(data["variants"])
    if len(new) < len(t.variants) and await db.scalar(
            select(StaffTestAttempt.id).where(StaffTestAttempt.test_id == t.id, StaffTestAttempt.variant >= len(new)).limit(1)):
        raise conflict("Этот вариант уже сдавали: его нельзя убрать")
    for k in ("title", "description", "scale", "role_codes", "minutes", "is_published"):
        setattr(t, k, data[k])
    t.variants = new
    await write_audit(db, actor_id=actor.id, action="training.test_edit", entity="staff_test", entity_id=t.id, ip=actor.ip, note=t.title)
    await db.commit()
    return {"id": t.id}


@router.delete("/training/tests/{test_id}", status_code=204)
async def remove_test(test_id: int, db: DB, actor: Actor = require(*EDIT)) -> None:
    """To the archive: the results that were given stay in the database."""
    t = await _test(db, test_id)
    t.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="training.test_remove", entity="staff_test", entity_id=t.id, ip=actor.ip, note=t.title)
    await db.commit()


# ---------- taking a test ----------
def _paper(t: StaffTest, a: StaffTestAttempt) -> dict:
    """What the one who takes the test sees: no key, no rubric."""
    v = t.variants[a.variant]
    over = a.status != "in_progress"
    return {"id": a.id, "test_id": t.id, "title": t.title, "variant": v["name"], "status": a.status, "started_at": a.started_at,
            "deadline": a.deadline, "finished_at": a.finished_at, "answers": a.answers, "max_score": top(v),
            "score": a.score if a.status == "done" else None, "comment": a.comment if a.status == "done" else None,
            "scale": t.scale if over else None,
            "questions": [{"id": q["id"], "kind": q["kind"], "text": q["text"], "options": q["options"], "points": q["points"]}
                          for q in v["questions"]]}


@router.post("/training/tests/{test_id}/start")
async def start(test_id: int, db: DB, actor: Actor = require("training", "view")) -> dict:
    t = await _test(db, test_id)
    if not _for_me(actor, t) or not t.is_published and not actor.can(*EDIT):
        raise not_found("Тест")
    if not t.variants:
        raise bad_request("В тесте нет вопросов")
    a = await _last(db, t.id, actor.id)
    if a:
        await expire(db, t, a)
        if a.status == "in_progress":
            return _paper(t, a)
        if not a.retake:
            raise conflict("Вы уже сдали этот тест. Пересдачу разрешает администратор")
        a.retake = False
    had = set(await db.scalars(select(StaffTestAttempt.variant).where(StaffTestAttempt.test_id == t.id, StaffTestAttempt.user_id == actor.id)))
    free = [i for i in range(len(t.variants)) if i not in had] or list(range(len(t.variants)))
    at = now()
    a = StaffTestAttempt(test_id=t.id, user_id=actor.id, variant=random.choice(free), answers={}, marks={}, started_at=at,
                         deadline=at + timedelta(minutes=t.minutes) if t.minutes else None, max_score=0)
    a.max_score = top(t.variants[a.variant])
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return _paper(t, a)


class AnswersIn(In):
    answers: dict[str, int | str] = Field(default_factory=dict)


def _take(t: StaffTest, a: StaffTestAttempt, given: dict) -> None:
    qs = {q["id"]: q for q in t.variants[a.variant]["questions"]}
    kept = dict(a.answers)
    for qid, val in given.items():
        q = qs.get(qid)
        if q is None:
            continue
        if q["kind"] == "single":
            if isinstance(val, int) and not isinstance(val, bool) and 0 <= val < len(q["options"]):
                kept[qid] = val
        elif isinstance(val, str):
            kept[qid] = val[:8000]
    a.answers = kept


async def _own(db: DB, actor: Actor, attempt_id: int) -> tuple[StaffTest, StaffTestAttempt]:
    a = await db.get(StaffTestAttempt, attempt_id)
    if a is None or a.user_id != actor.id:
        raise not_found("Попытка")
    t = await db.get(StaffTest, a.test_id)
    await expire(db, t, a)
    return t, a


@router.get("/training/test-attempts/{attempt_id}")
async def attempt(attempt_id: int, db: DB, actor: Actor = require("training", "view")) -> dict:
    t, a = await _own(db, actor, attempt_id)
    return _paper(t, a)


@router.put("/training/test-attempts/{attempt_id}/answers")
async def save_answers(attempt_id: int, body: AnswersIn, db: DB, actor: Actor = require("training", "view")) -> dict:
    t, a = await _own(db, actor, attempt_id)
    if a.status != "in_progress":
        raise conflict("Тест уже завершён")
    _take(t, a, body.answers)
    await db.commit()
    return {"saved": len(a.answers)}


@router.post("/training/test-attempts/{attempt_id}/finish")
async def finish(attempt_id: int, body: AnswersIn, db: DB, actor: Actor = require("training", "view")) -> dict:
    t, a = await _own(db, actor, attempt_id)
    if a.status == "in_progress":
        _take(t, a, body.answers)
        settle(t, a)
        await write_audit(db, actor_id=actor.id, action="training.test_done", entity="staff_test", entity_id=t.id, ip=actor.ip, note=t.title)
        await db.commit()
        await db.refresh(a)
    return _paper(t, a)


# ---------- results and checking ----------
async def _seen_users(db: DB, actor: Actor) -> set[int] | None:
    """Whose results the person may see: None = everyone; a branch scope = the staff of his branches."""
    if actor.can(*EDIT):
        return None
    if not actor.can("training", "progress"):
        raise forbidden()
    allowed = actor.branches_for("training", "progress")
    if allowed is None:
        return None
    return set(await db.scalars(select(UserBranch.user_id).where(UserBranch.branch_id.in_(allowed))))


def _row(a: StaffTestAttempt, t: StaffTest, u: User | None) -> dict:
    return {"id": a.id, "user_id": a.user_id, "full_name": u.full_name if u else "—", "position": u.position if u else None,
            "variant": t.variants[a.variant]["name"] if a.variant < len(t.variants) else "", "status": a.status,
            "auto_score": a.auto_score, "score": a.score, "max_score": a.max_score, "started_at": a.started_at,
            "finished_at": a.finished_at, "retake": a.retake}


@router.get("/training/tests/{test_id}/results")
async def results(test_id: int, db: DB, actor: Actor = require("training", "view")) -> dict:
    t = await _test(db, test_id)
    seen = await _seen_users(db, actor)
    rows = list(await db.scalars(select(StaffTestAttempt).where(StaffTestAttempt.test_id == t.id).order_by(StaffTestAttempt.id.desc())))
    for a in rows:
        await expire(db, t, a)
    rows = [a for a in rows if a.status != "in_progress" and (seen is None or a.user_id in seen)]
    users = {u.id: u for u in await db.scalars(select(User).where(User.id.in_({a.user_id for a in rows} or {-1})))}
    return {"test": _head(t), "can_review": actor.can(*EDIT), "items": [_row(a, t, users.get(a.user_id)) for a in rows]}


async def _checked(db: DB, actor: Actor, attempt_id: int) -> tuple[StaffTest, StaffTestAttempt]:
    a = await db.get(StaffTestAttempt, attempt_id)
    if a is None:
        raise not_found("Попытка")
    seen = await _seen_users(db, actor)
    if seen is not None and a.user_id not in seen:
        raise not_found("Попытка")
    t = await db.get(StaffTest, a.test_id)
    await expire(db, t, a)
    if a.status == "in_progress":
        raise bad_request("Сотрудник ещё не закончил тест")
    return t, a


@router.get("/training/test-attempts/{attempt_id}/review")
async def review_sheet(attempt_id: int, db: DB, actor: Actor = require("training", "view")) -> dict:
    """The answers next to the key: for the checker."""
    t, a = await _checked(db, actor, attempt_id)
    u = await db.get(User, a.user_id)
    v = t.variants[a.variant]
    return {**_row(a, t, u), "title": t.title, "scale": t.scale, "comment": a.comment, "can_review": actor.can(*EDIT),
            "questions": [{**q, "answer": a.answers.get(q["id"]), "mark": a.marks.get(q["id"]),
                           "right": a.answers.get(q["id"]) == q["correct"] if q["kind"] == "single" else None} for q in v["questions"]]}


class ReviewIn(In):
    marks: dict[str, int] = Field(default_factory=dict)
    comment: str | None = Field(default=None, max_length=4000)


@router.put("/training/test-attempts/{attempt_id}/review")
async def review(attempt_id: int, body: ReviewIn, db: DB, actor: Actor = require(*EDIT)) -> dict:
    t, a = await _checked(db, actor, attempt_id)
    tasks = [q for q in t.variants[a.variant]["questions"] if q["kind"] == "text"]
    marks = {}
    for q in tasks:
        if q["id"] not in body.marks:
            raise bad_request("Поставьте баллы за каждое письменное задание")
        m = body.marks[q["id"]]
        if not 0 <= m <= q["points"]:
            raise bad_request(f"Баллы за задание: от 0 до {q['points']}")
        marks[q["id"]] = m
    a.marks, a.comment = marks, (body.comment or "").strip() or None
    a.score, a.status, a.reviewed_by = a.auto_score + sum(marks.values()), "done", actor.id
    await write_audit(db, actor_id=actor.id, action="training.test_review", entity="staff_test", entity_id=t.id, ip=actor.ip,
                      note=f"{t.title}: {a.score}/{a.max_score}")
    from app.services.messaging import notify_user

    await notify_user(db, a.user_id, "training", f"Тест проверен: {t.title}", f"{a.score} из {a.max_score}", link="/training?tab=exams")
    await db.commit()
    return {"score": a.score, "status": a.status}


@router.post("/training/test-attempts/{attempt_id}/retake")
async def allow_retake(attempt_id: int, db: DB, actor: Actor = require(*EDIT)) -> dict:
    """One more try: the old result stays in the list."""
    t, a = await _checked(db, actor, attempt_id)
    last = await _last(db, t.id, a.user_id)
    if last.id != a.id:
        raise conflict("У сотрудника уже есть более новая попытка")
    a.retake = True
    await write_audit(db, actor_id=actor.id, action="training.test_retake", entity="staff_test", entity_id=t.id, ip=actor.ip, note=t.title)
    from app.services.messaging import notify_user

    await notify_user(db, a.user_id, "training", f"Можно пересдать тест: {t.title}", link="/training?tab=exams")
    await db.commit()
    return {"retake": True}
