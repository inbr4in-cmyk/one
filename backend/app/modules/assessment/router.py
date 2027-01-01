"""Test builder, public QR placement test (ТЗ 6) and final level tests (ТЗ 5.5)."""
import hashlib
import hmac
import re
from datetime import date, datetime, time, timedelta
from typing import Annotated

import jwt
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import or_, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, CurrentActor, ensure_staff_mfa, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.ratelimit import client_ip, hit
from app.core.schemas import ORM, In
from app.core.security import create_purpose_token, decode_purpose_token, normalize_phone
from app.models import Attempt, Branch, Group, GroupMember, Lead, LeadEvent, Level, OldTestScore, Question, Student, Test
from app.models.crm import LeadSource
from app.modules.crm.service import create_lead, crm_people, find_by_phone
from app.modules.students.scope import get_student_scoped
from app.services.clock import at_local, local, now, today
from app.services.coins import award_auto
from app.services.messaging import notify_user
from app.services.payroll import accrue_once
from app.services.values import rate

router = APIRouter(tags=["tests"])


# ---------- answers ----------
# QA C-2: answers are {question_id: option index | [option indexes] | "text"}, nothing else, and bounded in size.
QuestionKey = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,9}$")]
OptionIndex = Annotated[int, Field(ge=0, le=99)]
Answer = OptionIndex | Annotated[list[OptionIndex], Field(max_length=20)] | Annotated[str, Field(max_length=2000)]
Answers = Annotated[dict[QuestionKey, Answer], Field(max_length=300)]
# The page may submit a little after the timer ends (network, slow phone).
SUBMIT_GRACE = timedelta(minutes=2)


# ---------- scoring ----------
def norm(s: str) -> str:
    """A typed answer as it is compared: case, spaces, the final «?» or «.» and the kind of apostrophe do not matter."""
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'").lower().strip().rstrip("?.!").strip()
    return " ".join(s.split())


def is_right(q: Question, a) -> bool | None:
    """True/False for a question checked by the key, None for one a person checks (writing, speaking)."""
    if q.kind in ("text", "video"):
        return None
    if q.kind == "input":
        return isinstance(a, str) and norm(a) in {norm(str(x)) for x in (q.accept or [])}
    picked = sorted({x for x in a if isinstance(x, int)}) if isinstance(a, list) else ([a] if isinstance(a, int) else [])
    return bool(picked) and picked == sorted(set(q.correct or []))


def score(questions: list[Question], answers: dict) -> tuple[int, bool]:
    """Returns (auto score, needs manual review). Answers: {question_id: [option indexes] | "text"}."""
    total, manual = 0, False
    for q in questions:
        a = answers.get(str(q.id))
        if q.kind in ("text", "video"):
            manual = manual or bool(a)
            continue
        if q.kind == "input":
            total += q.points if is_right(q, a) else 0
            continue
        picked = sorted({x for x in a if isinstance(x, int)}) if isinstance(a, list) else ([a] if isinstance(a, int) else [])
        if picked and picked == sorted(set(q.correct or [])):
            total += q.points
    return total, manual


def recommend(test: Test, value: int) -> int | None:
    best = None
    for row in sorted(test.scale or [], key=lambda r: r.get("min", 0)):
        if value >= int(row.get("min", 0)):
            best = row.get("level_id")
    return best


# ---------- builder ----------
class ScaleRow(In):
    min: int = Field(ge=0, le=1000)
    level_id: int = Field(ge=1)


class TestIn(In):
    kind: str = Field(pattern="^(placement|progress|final|training)$")
    title: str = Field(min_length=2, max_length=255)
    level_id: int | None = Field(default=None, ge=1)
    max_score: int = Field(default=150, ge=1, le=1000)
    pass_score: int | None = Field(default=None, ge=0, le=1000)
    time_limit_min: int | None = Field(default=None, ge=1, le=300)
    scale: list[ScaleRow] = Field(default=[], max_length=30)
    is_published: bool = False

    @model_validator(mode="after")
    def _limits(self):
        if self.pass_score is not None and self.pass_score > self.max_score:
            raise ValueError("Проходной балл больше максимума")
        if any(r.min > self.max_score for r in self.scale):
            raise ValueError("Порог шкалы больше максимума")
        return self


class TestOut(ORM):
    id: int
    kind: str
    title: str
    level_id: int | None
    max_score: int
    pass_score: int | None
    time_limit_min: int | None
    scale: list | dict
    is_published: bool
    questions: int = 0
    staged: bool = False  # made of timed stages: can be tried by staff («Тестовый режим»)


class QuestionIn(In):
    order: int = 0
    kind: str = Field(default="single", pattern="^(single|multi|text|input|video)$")
    text: str = Field(min_length=1, max_length=2000)
    options: list[Annotated[str, Field(max_length=500)]] = Field(default=[], max_length=20)
    correct: list[OptionIndex] = Field(default=[], max_length=20)
    points: int = Field(default=1, ge=0, le=150)
    # a staged test (owner 18.12.2026: the methodist edits the tests): the stage and the accepted typed answers
    part: str | None = Field(default=None, max_length=16)
    accept: list[Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=20)


class QuestionOut(ORM):
    id: int
    order: int
    kind: str
    text: str
    options: list | dict
    correct: list | dict
    points: int
    part: str | None = None
    accept: list | None = None


def _check_question(t: Test, body: QuestionIn) -> None:
    if body.kind in ("single", "multi") and (len(body.options) < 2 or not body.correct or max(body.correct) >= len(body.options)):
        raise bad_request("Нужны минимум 2 варианта и правильный ответ")
    if body.kind == "input" and not [x for x in (body.accept or []) if x.strip()]:
        raise bad_request("Напишите хотя бы один правильный ответ")
    if t.parts and body.part not in {p["id"] for p in t.parts}:
        raise bad_request("Выберите задание теста")


@router.get("/tests", response_model=list[TestOut])
async def list_tests(db: DB, actor: Actor = require("tests", "view"), kind: str | None = None) -> list[TestOut]:
    q = select(Test).where(Test.archived_at.is_(None))
    if kind:
        q = q.where(Test.kind == kind)
    out = []
    for t in await db.scalars(q.order_by(Test.kind, Test.id)):
        o = TestOut.model_validate(t)
        o.questions = len((await db.scalars(select(Question.id).where(Question.test_id == t.id, Question.archived_at.is_(None)))).all())
        o.staged = bool(t.parts)
        out.append(o)
    return out


@router.post("/tests", response_model=TestOut, status_code=201)
async def create_test(body: TestIn, db: DB, actor: Actor = require("tests", "edit")) -> TestOut:
    t = Test(**body.model_dump())
    db.add(t)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="test.create", entity="test", entity_id=t.id, ip=actor.ip)
    await db.commit()
    return TestOut.model_validate(t)


@router.put("/tests/{test_id}", response_model=TestOut)
async def update_test(test_id: int, body: TestIn, db: DB, actor: Actor = require("tests", "edit")) -> TestOut:
    t = await db.get(Test, test_id)
    if t is None:
        raise not_found("Тест")
    for k, v in body.model_dump().items():
        setattr(t, k, v)
    await write_audit(db, actor_id=actor.id, action="test.update", entity="test", entity_id=t.id, ip=actor.ip)
    await db.commit()
    return TestOut.model_validate(t)


@router.get("/tests/{test_id}/questions", response_model=list[QuestionOut])
async def questions(test_id: int, db: DB, actor: Actor = require("tests", "edit")) -> list[QuestionOut]:
    rows = await db.scalars(select(Question).where(Question.test_id == test_id, Question.archived_at.is_(None)).order_by(Question.order, Question.id))
    return [QuestionOut.model_validate(q) for q in rows]


@router.post("/tests/{test_id}/questions", response_model=QuestionOut, status_code=201)
async def add_question(test_id: int, body: QuestionIn, db: DB, actor: Actor = require("tests", "edit")) -> QuestionOut:
    t = await db.get(Test, test_id)
    if t is None:
        raise not_found("Тест")
    _check_question(t, body)
    data = body.model_dump()
    if body.kind in ("text", "video", "input"):
        data["options"], data["correct"] = [], []
    q = Question(test_id=test_id, **data)
    db.add(q)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="test.question_add", entity="test", entity_id=t.id, ip=actor.ip, after={"question": q.id})
    await db.commit()
    return QuestionOut.model_validate(q)


@router.put("/questions/{question_id}", response_model=QuestionOut)
async def update_question(question_id: int, body: QuestionIn, db: DB, actor: Actor = require("tests", "edit")) -> QuestionOut:
    q = await db.get(Question, question_id)
    if q is None:
        raise not_found("Вопрос")
    t = await db.get(Test, q.test_id)
    data = body.model_dump(exclude_unset=True)
    merged = QuestionIn(**{"order": q.order, "kind": q.kind, "text": q.text, "options": q.options or [], "correct": q.correct or [],
                           "points": q.points, "part": q.part, "accept": q.accept, **data})
    _check_question(t, merged)
    before = {"text": q.text, "options": q.options, "correct": q.correct, "accept": q.accept, "points": q.points}
    for k, v in data.items():
        setattr(q, k, v)
    await write_audit(db, actor_id=actor.id, action="test.question_edit", entity="test", entity_id=t.id, ip=actor.ip,
                      before={"question": q.id, **before})
    await db.commit()
    return QuestionOut.model_validate(q)


class PartIn(In):
    id: str = Field(min_length=1, max_length=16)
    section: str | None = Field(None, max_length=60)
    title: str | None = Field(None, max_length=300)
    minutes: int = Field(ge=1, le=180)
    hint: str | None = Field(None, max_length=1000)
    text_title: str | None = Field(None, max_length=300)
    text: str | None = Field(None, max_length=20000)
    seconds: int | None = Field(None, ge=10, le=600)


@router.put("/tests/{test_id}/parts")
async def update_parts(test_id: int, body: list[PartIn], db: DB, actor: Actor = require("tests", "edit")) -> list[dict]:
    """The stages of a staged test (owner 18.12.2026: the methodist edits the tests): titles, task text, minutes.
    Stages are not added or removed here; the audio and the word bank stay as loaded."""
    t = await db.get(Test, test_id)
    if t is None or not t.parts:
        raise not_found("Тест")
    have = {p["id"]: p for p in t.parts}
    if sorted(x.id for x in body) != sorted(have):
        raise bad_request("Список заданий не совпадает с тестом")
    by = {x.id: x for x in body}
    out = []
    for p in t.parts:
        x = by[p["id"]]
        out.append({**p, **{k: v for k, v in x.model_dump().items() if k != "id" and (v is not None or k in p)}})
    await write_audit(db, actor_id=actor.id, action="test.parts_edit", entity="test", entity_id=t.id, ip=actor.ip,
                      before={"parts": [{k: p.get(k) for k in ("id", "title", "minutes", "hint")} for p in t.parts]})
    t.parts = out
    await db.commit()
    return out


@router.post("/tests/{test_id}/archive", status_code=204)
async def archive_test(test_id: int, db: DB, actor: Actor = require("tests", "edit")) -> None:
    """«Удалить тест» (owner 18.12.2026): hidden from the lists; attempts, scores and certificates stay. A test planned
    for a group and not started yet is taken away with it."""
    from app.models import TestSession

    t = await db.get(Test, test_id)
    if t is None or t.archived_at is not None:
        raise not_found("Тест")
    if await db.scalar(select(TestSession.id).where(TestSession.test_id == t.id, TestSession.status == "running").limit(1)):
        raise bad_request("Этот тест сейчас идёт в группе: дождитесь конца")
    planned = list(await db.scalars(select(TestSession).where(TestSession.test_id == t.id, TestSession.status == "planned")))
    for ts in planned:
        await db.delete(ts)
    t.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="test.archive", entity="test", entity_id=t.id, ip=actor.ip,
                      after={"title": t.title, "planned_removed": len(planned)})
    await db.commit()


@router.get("/tests/{test_id}/parts")
async def get_parts(test_id: int, db: DB, actor: Actor = require("tests", "edit")) -> list[dict]:
    t = await db.get(Test, test_id)
    if t is None:
        raise not_found("Тест")
    return t.parts or []


@router.post("/questions/{question_id}/archive", status_code=204)
async def archive_question(question_id: int, db: DB, actor: Actor = require("tests", "edit")) -> None:
    q = await db.get(Question, question_id)
    if q is None:
        raise not_found("Вопрос")
    q.archived_at = now()
    await db.commit()


# ---------- QR placement test (public, no login) ----------
def qr_token(branch_id: int) -> str:
    sig = hmac.new(get_settings().jwt_secret.encode(), f"qr:{branch_id}".encode(), hashlib.sha256).hexdigest()[:16]
    return f"{branch_id}-{sig}"


def branch_from_token(token: str) -> int:
    try:
        bid = int(token.split("-", 1)[0])
    except ValueError:
        raise not_found("Ссылка") from None
    if not hmac.compare_digest(qr_token(bid), token):
        raise not_found("Ссылка")
    return bid


@router.get("/branches/{branch_id}/qr")
async def branch_qr(branch_id: int, request: Request, actor: Actor = require("tests", "view")) -> dict:
    token = qr_token(branch_id)
    return {"token": token, "path": f"/t/{token}"}


class PublicQuestion(BaseModel):
    id: int
    kind: str
    text: str
    options: list


async def _placement(db: DB) -> Test:
    t = await db.scalar(select(Test).where(Test.kind == "placement", Test.is_published.is_(True), Test.archived_at.is_(None))
                        .order_by(Test.id.desc()))
    if t is None:
        raise not_found("Тест")
    return t


@router.get("/public/placement/{token}")
async def public_test(token: str, db: DB) -> dict:
    bid = branch_from_token(token)
    branch = await db.get(Branch, bid)
    t = await _placement(db)
    qs = await db.scalars(select(Question).where(Question.test_id == t.id, Question.archived_at.is_(None)).order_by(Question.order, Question.id))
    # Correct answers never leave the server.
    return {"branch": branch.name if branch else "", "title": t.title, "time_limit_min": t.time_limit_min,
            "questions": [PublicQuestion(id=q.id, kind=q.kind, text=q.text, options=q.options or []).model_dump() for q in qs]}


class StartIn(In):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=10, max_length=20)
    age: int | None = Field(default=None, ge=3, le=99)
    parent_name: str | None = Field(default=None, max_length=120)
    parent_phone: str | None = Field(default=None, max_length=20)
    consent: bool


@router.post("/public/placement/{token}/start")
async def start(token: str, body: StartIn, request: Request, db: DB) -> dict:
    await hit(f"placement:{client_ip(request)}", 10, 3600)
    if not body.consent:
        raise bad_request("Нужно согласие на обработку персональных данных")
    bid = branch_from_token(token)
    t = await _placement(db)
    phone = normalize_phone(body.phone)
    if len(phone) != 12 or not phone.startswith("+7"):
        raise bad_request("Укажите казахстанский номер +7")
    a = Attempt(test_id=t.id, branch_id=bid, taker_name=body.name, taker_phone=phone, started_at=now(),
                answers={"_meta": {"age": body.age, "parent_name": body.parent_name,
                                   "parent_phone": normalize_phone(body.parent_phone) if body.parent_phone else None}})
    db.add(a)
    await db.commit()
    return {"attempt_id": a.id, "attempt_token": create_purpose_token(a.id, "attempt", minutes=90)}


class SubmitIn(In):
    attempt_token: str = Field(max_length=1000)
    answers: Answers

    @field_validator("answers", mode="before")
    @classmethod
    def _drop_meta(cls, v):
        return {k: x for k, x in v.items() if k != "_meta"} if isinstance(v, dict) else v


@router.post("/public/placement/submit")
async def submit(body: SubmitIn, request: Request, db: DB) -> dict:
    await hit(f"placement-submit:{client_ip(request)}", 20, 3600)
    try:
        attempt_id = decode_purpose_token(body.attempt_token, "attempt")
    except jwt.PyJWTError:
        raise HTTPException(401, "Время теста истекло, начните заново") from None
    # Row lock: two parallel submits of one attempt can't both score it.
    a = await db.scalar(select(Attempt).where(Attempt.id == attempt_id).with_for_update()
                        .execution_options(populate_existing=True))
    if a is None or a.status != "in_progress":
        raise bad_request("Тест уже завершён")
    t = await db.get(Test, a.test_id)
    t_now = now()
    if t.time_limit_min and t_now > a.started_at + timedelta(minutes=t.time_limit_min) + SUBMIT_GRACE:
        a.status, a.finished_at = "expired", t_now
        await db.commit()
        raise bad_request("Время теста истекло, начните заново")
    qs = list(await db.scalars(select(Question).where(Question.test_id == t.id, Question.archived_at.is_(None))))
    auto, _ = score(qs, body.answers)
    meta_ = (a.answers or {}).get("_meta", {})
    a.answers = {**body.answers, "_meta": meta_}
    a.auto_score = a.score = auto
    a.status, a.finished_at = "done", t_now
    a.recommended_level_id = recommend(t, auto)
    level = await db.get(Level, a.recommended_level_id) if a.recommended_level_id else None
    # ТЗ 6: attach to the existing lead by phone, otherwise create a lead from the QR test.
    # Only leads of the QR's branch: a test taken in one branch never touches another branch's lead.
    parent_phone = meta_.get("parent_phone")
    lead = await find_by_phone(db, a.taker_phone, a.branch_id) or (
        await find_by_phone(db, parent_phone, a.branch_id) if parent_phone else None)
    result = f"Тест уровня: {auto} баллов → {level.name if level else '—'}"
    if lead is None:
        lead = await create_lead(db, full_name=a.taker_name, phone=a.taker_phone, branch_id=a.branch_id, source=LeadSource.QR,
                                 owner_id=None, age=meta_.get("age"), parent_name=meta_.get("parent_name"),
                                 parent_phone=parent_phone)
    if lead.level_id is None and lead.placement_score is None:
        lead.placement_score, lead.level_id = auto, a.recommended_level_id
    elif lead.level_id != a.recommended_level_id or lead.placement_score != auto:
        # Someone with this phone took the test again: the level on the card is changed by a person, not by the link.
        result += " (уровень в карточке не изменён — проверьте и подтвердите)"
    lead.last_activity_at = t_now
    a.lead_id = lead.id
    db.add(LeadEvent(lead_id=lead.id, at=t_now, kind="test", text=result, actor_id=None,
                     meta={"attempt_id": a.id, "score": auto, "level_id": a.recommended_level_id}))
    if lead.assignee_id:
        await notify_user(db, lead.assignee_id, "lead", f"{lead.full_name} прошёл тест уровня: {level.name if level else auto}",
                          link=f"/crm/leads/{lead.id}")
    await db.commit()
    return {"score": auto, "max": t.max_score, "level": level.name if level else None}


# ---------- final tests (ТЗ 5.5) ----------
class ResultIn(In):
    student_id: int = Field(ge=1)
    answers: Answers | None = None
    manual_score: int | None = Field(default=None, ge=0, le=1000)


class AttemptOut(ORM):
    id: int
    test_id: int
    student_id: int | None
    lead_id: int | None
    auto_score: int
    manual_score: int | None
    score: int
    status: str
    recommended_level_id: int | None
    finished_at: datetime | None = None
    test_title: str | None = None
    test_kind: str | None = None
    max_score: int | None = None
    duration_sec: int | None = None  # a group test taken online: how long it took
    session_id: int | None = None
    # a score typed in by hand from the time before the site: `old_id` is its row, the level is in the title
    old_id: int | None = None
    level_id: int | None = None
    can_delete: bool = False


async def _group_on(db: DB, student_id: int, level_id: int, on: date) -> Group | None:
    """The group the student was in on the test day. A group keeps its id when it moves up a level (its level is
    rewritten), so the group of that day is taken whatever its level is now: the one still on the test's level, else
    the one now on the next level, else the only group of that day; then the last group ever of the test's level."""
    from app.models import Level

    day = list(await db.scalars(
        select(Group).join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.student_id == student_id, GroupMember.joined_on <= on,
               or_(GroupMember.left_on.is_(None), GroupMember.left_on > on), Group.kind != "club")
        .order_by(GroupMember.joined_on.desc())))
    nxt = await db.scalar(select(Level.next_level_id).where(Level.id == level_id))
    for pick in ([g for g in day if g.level_id == level_id], [g for g in day if nxt and g.level_id == nxt],
                 day if len(day) == 1 else []):
        if pick:
            return pick[0]
    return await db.scalar(select(Group).join(GroupMember, GroupMember.group_id == Group.id)
                           .where(GroupMember.student_id == student_id, Group.level_id == level_id)
                           .order_by(GroupMember.left_on.is_(None).desc(), GroupMember.joined_on.desc()).limit(1))


async def no_final_bonus(db: DB, level_id: int) -> bool:
    """Owner, 17.12.2026: Family and Friends levels (FF1…FF4) give no final bonus; it starts from Beginner."""
    from app.models import Level

    lv = await db.get(Level, level_id)
    return lv is not None and any(re.match(r"\s*(ff|family)", (x or "").lower()) for x in (lv.name, lv.code, lv.cert_code))


async def give_final_bonus(db: DB, s: Student, level_id: int | None, score: int | None, max_score: int | None, on: date,
                           actor_id: int | None) -> dict | None:
    """1 000 tg to the teacher for a good final (from 60 % of the points); once per student and level (the same ref for
    an online attempt and a hand-typed old score, so one never pays twice). Returns the new row, or why it was skipped."""
    from app.modules.assessment.sessions import THRESHOLDS

    if not (level_id and max_score and score is not None and score * 100 >= THRESHOLDS["final"] * max_score):
        return None
    if await no_final_bonus(db, level_id):
        return None
    g = await _group_on(db, s.id, level_id, on)
    if g is None or not g.teacher_id:
        return {"skip": "не нашлась группа ученика на день теста" if g is None else "у группы нет учителя", "student": s.full_name,
                "score": f"{score}/{max_score}", "day": on}
    amount = await rate(db, "teacher_final_test_bonus", on)
    if await accrue_once(db, user_id=g.teacher_id, kind="final_test", amount=amount, ref=(f"final:{level_id}", s.id), on=on,
                         branch_id=g.branch_id, description=f"Финальный тест: {s.full_name}, {score}/{max_score}", created_by=actor_id):
        return {"teacher_id": g.teacher_id, "student": s.full_name, "score": f"{score}/{max_score}", "amount": amount, "day": on,
                "group": g.name}
    return None


async def final_bonus(db: DB, a: Attempt, t: Test, s: Student, on: date, actor_id: int | None) -> dict | None:
    r = await give_final_bonus(db, s, t.level_id, a.score, t.max_score, on, actor_id)
    return None if r and "skip" in r else r


async def final_bonus_backfill(db: DB, commit: bool, since: date | None = None, until: date | None = None) -> None:
    """Job final-bonus-preview|fix [from] [to] (owner 17.12.2026): the finals already done when the bar was 100 points,
    online attempts and the scores typed in by hand («старые тесты»); dated the test day, so November goes into November."""
    from app.models import Level, OldTestScore, User

    facts = []  # (day, student id, level id, score, max)
    for a, t in (await db.execute(select(Attempt, Test).join(Test, Test.id == Attempt.test_id)
                                  .where(Test.kind == "final", Attempt.status == "done", Attempt.student_id.is_not(None),
                                         Attempt.voided_at.is_(None)))).all():
        facts.append((local(a.finished_at).date() if a.finished_at else today(), a.student_id, t.level_id, a.score, t.max_score))
    for o in await db.scalars(select(OldTestScore).where(OldTestScore.kind == "final", OldTestScore.archived_at.is_(None))):
        facts.append((o.taken_on, o.student_id, o.level_id, o.score, o.max_score))
    made, skipped = [], []
    for day, sid, lid, score, top in sorted(facts, key=lambda f: (f[0], f[1])):
        if (since and day < since) or (until and day > until):
            continue
        s = await db.get(Student, sid)
        r = await give_final_bonus(db, s, lid, score, top, day, None)
        if not r:
            continue
        r["level"] = (await db.get(Level, lid)).name
        if "skip" in r:
            skipped.append(r)
            continue
        r["teacher"] = (await db.get(User, r["teacher_id"])).full_name
        made.append(r)
    for r in made:
        print(f"{r['day']:%d.%m.%Y}  {r['teacher']}  +{r['amount']}  {r['student']}  {r['level']}  {r['score']}  ({r['group']})")
    for r in skipped:
        print(f"SKIP {r['day']:%d.%m.%Y}  {r['student']}  {r['level']}  {r['score']}: {r['skip']}")
    by_month: dict[str, int] = {}
    for r in made:
        by_month[f"{r['day']:%m.%Y}"] = by_month.get(f"{r['day']:%m.%Y}", 0) + r["amount"]
    print(f"{len(made)} bonuses, {sum(r['amount'] for r in made)} tg", by_month, f"skipped {len(skipped)}",
          "SAVED" if commit else "(preview, nothing saved)")
    await (db.commit() if commit else db.rollback())


async def finalize_final(db: DB, a: Attempt, t: Test, actor_id: int | None) -> None:
    """A good final test → 1 000 tg to the student's teacher, once per student and level; coins to the student.

    «Good» (owner, 17.12.2026) = the line agreed on 28.11: from 60 % of the test's points (below is the red zone)."""
    a.status, a.finished_at = "done", a.finished_at or now()
    a.score = a.auto_score + (a.manual_score or 0)
    s = await db.get(Student, a.student_id)
    d = today()
    await final_bonus(db, a, t, s, d, actor_id)
    from app.services.certificates import on_final_done
    await on_final_done(db, a, t, actor_id)  # the certificate (owner's ТЗ, 17.12.2026)
    if t.pass_score is None or a.score >= t.pass_score:
        await award_auto(db, s.id, "final_test", ("test", t.id), f"Финальный тест: {a.score}")


async def _bonus_teacher(db: DB, s: Student, t: Test) -> int | None:
    return await db.scalar(select(Group.teacher_id).join(GroupMember, GroupMember.group_id == Group.id)
                           .where(GroupMember.student_id == s.id, GroupMember.left_on.is_(None), Group.level_id == t.level_id))


async def _hold_for_approval(db: DB, a: Attempt, s: Student, t: Test) -> None:
    """A hand-entered score that would pay the person entering it waits for an admin (no self-approved bonuses)."""
    a.status = "needs_review"
    for uid in await crm_people(db, s.branch_id, "tests", "review"):
        if uid != a.reviewed_by:
            await notify_user(db, uid, "test", f"Подтвердите результат теста: {s.full_name}", body=f"{t.title}",
                              link=f"/tests/attempts/{a.id}")


@router.post("/tests/{test_id}/results", response_model=AttemptOut, status_code=201)
async def record_result(test_id: int, body: ResultIn, db: DB, actor: Actor = require("tests", "review")) -> AttemptOut:
    t = await db.get(Test, test_id)
    if t is None or t.kind != "final":
        raise not_found("Финальный тест")
    s = await get_student_scoped(db, actor, body.student_id)
    qs = list(await db.scalars(select(Question).where(Question.test_id == t.id, Question.archived_at.is_(None))))
    auto, needs = score(qs, body.answers or {})
    a = Attempt(test_id=t.id, student_id=s.id, user_id=s.user_id, branch_id=s.branch_id, answers=body.answers or {},
                auto_score=auto, manual_score=body.manual_score, started_at=now(), finished_at=now(),
                status="needs_review" if needs and body.manual_score is None else "done", reviewed_by=actor.id)
    if body.answers is None and body.manual_score is not None:
        a.auto_score = 0
    if a.auto_score + (a.manual_score or 0) > t.max_score:
        raise bad_request(f"Сумма больше максимума {t.max_score}")
    db.add(a)
    await db.flush()
    if a.status == "done" and body.manual_score is not None and await _bonus_teacher(db, s, t) == actor.id:
        await _hold_for_approval(db, a, s, t)
    elif a.status == "done":
        await finalize_final(db, a, t, actor.id)
    await write_audit(db, actor_id=actor.id, action="test.result", entity="attempt", entity_id=a.id, branch_id=s.branch_id,
                      ip=actor.ip, after={"student_id": s.id, "score": a.auto_score + (a.manual_score or 0)})
    await db.commit()
    return AttemptOut.model_validate(a)


class ReviewIn(In):
    manual_score: int = Field(ge=0, le=1000)


@router.put("/attempts/{attempt_id}/review", response_model=AttemptOut)
async def review(attempt_id: int, body: ReviewIn, db: DB, actor: Actor = require("tests", "review")) -> AttemptOut:
    a = await db.get(Attempt, attempt_id)
    if a is None or a.student_id is None:
        raise not_found("Попытка")
    await get_student_scoped(db, actor, a.student_id)
    t = await db.get(Test, a.test_id)
    if a.auto_score + body.manual_score > t.max_score:
        raise bad_request(f"Сумма больше максимума {t.max_score}")
    if a.status == "done":
        raise forbidden("Результат уже утверждён")
    a.manual_score, a.reviewed_by = body.manual_score, actor.id
    s = await db.get(Student, a.student_id)
    if await _bonus_teacher(db, s, t) == actor.id and not actor.is_owner:
        await _hold_for_approval(db, a, s, t)
    else:
        await finalize_final(db, a, t, actor.id)
    await db.commit()
    return AttemptOut.model_validate(a)


@router.get("/students/{student_id}/tests", response_model=list[AttemptOut])
async def student_tests(student_id: int, db: DB, actor: CurrentActor) -> list[AttemptOut]:
    ensure_staff_mfa(actor)
    if not actor.can("tests", "view") and not actor.can("students", "view"):
        raise forbidden()
    s = await get_student_scoped(db, actor, student_id)
    rows = (await db.execute(select(Attempt, Test).join(Test, Test.id == Attempt.test_id)
                             .where(Attempt.student_id == s.id).order_by(Attempt.id.desc()))).all()
    out = []
    for a, t in rows:
        o = AttemptOut.model_validate(a)
        o.test_title, o.test_kind, o.max_score = t.title, t.kind, t.max_score
        out.append(o)
    full = await _old_admin(db, actor)
    for x, lv in (await db.execute(select(OldTestScore, Level.name).join(Level, Level.id == OldTestScore.level_id).where(
            OldTestScore.student_id == s.id, OldTestScore.archived_at.is_(None)))).all():
        out.append(AttemptOut(id=-x.id, test_id=0, student_id=s.id, lead_id=None, auto_score=x.score, manual_score=None,
                              score=x.score, status="done", recommended_level_id=None, finished_at=at_local(x.taken_on, time(12)),
                              test_title=f"{lv} · {x.title}", test_kind=x.kind, max_score=x.max_score, old_id=x.id,
                              level_id=x.level_id, can_delete=full or x.added_by == actor.id))
    out.sort(key=lambda o: (o.finished_at is not None, o.finished_at or now()), reverse=True)
    return out


async def _old_admin(db, actor) -> bool:
    from app.services import retention

    return actor.can("students", "archive") or await retention.is_methodist(db, actor.id)


async def _may_add_old(db, actor, student_id: int) -> bool:
    """Old scores are typed in by the administrators, the methodist and (owner, 08.12.2026) a teacher for the
    students of his own groups. A teacher removes only what he typed in himself."""
    from app.services.chats import teaches

    return await _old_admin(db, actor) or await teaches(db, actor.id, [student_id])


@router.get("/students/{student_id}/old-tests/allowed")
async def may_add_old_score(student_id: int, db: DB, actor: CurrentActor) -> dict:
    ensure_staff_mfa(actor)
    return {"allowed": await _may_add_old(db, actor, student_id)}


class OldScoreIn(In):
    level_id: int = Field(ge=1)
    kind: str = Field(pattern="^(progress|final)$")
    number: int = Field(default=1, ge=1, le=12)
    score: int = Field(ge=0, le=1000)
    max_score: int = Field(default=100, ge=1, le=1000)
    taken_on: date | None = None

    @model_validator(mode="after")
    def _fits(self) -> "OldScoreIn":
        if self.score > self.max_score:
            raise ValueError("Баллов больше, чем максимум")
        return self


@router.post("/students/{student_id}/old-tests", status_code=201)
async def add_old_score(student_id: int, body: OldScoreIn, db: DB, actor: CurrentActor) -> dict:
    """«Добавить старый результат»: level, test, score, date (today when not given)."""
    ensure_staff_mfa(actor)
    if not await _may_add_old(db, actor, student_id):
        raise forbidden()
    s = await get_student_scoped(db, actor, student_id)
    level = await db.get(Level, body.level_id)
    if level is None:
        raise bad_request("Уровень не найден")
    day = body.taken_on or today()
    if day > today() or day.year < 2015:
        raise bad_request("Дата теста: не позже сегодняшнего дня")
    number = 1 if body.kind == "final" else body.number
    if await db.scalar(select(OldTestScore.id).where(
            OldTestScore.student_id == s.id, OldTestScore.level_id == level.id, OldTestScore.kind == body.kind,
            OldTestScore.number == number, OldTestScore.archived_at.is_(None)).limit(1)):
        raise bad_request("Этот тест у ученика уже записан")
    x = OldTestScore(student_id=s.id, level_id=level.id, kind=body.kind, number=number, score=body.score,
                     max_score=body.max_score, taken_on=day, added_by=actor.id)
    db.add(x)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="student.old_test", entity="student", entity_id=s.id, branch_id=s.branch_id,
                      ip=actor.ip, after={"test": f"{level.name} · {x.title}", "score": x.score, "max": x.max_score, "on": day.isoformat()})
    from app.services.certificates import on_old_final
    await on_old_final(db, x, actor.id)  # owner 18.12.2026: a good final typed in by hand gets its certificate too
    await db.commit()
    return {"id": x.id}


@router.delete("/students/{student_id}/old-tests/{score_id}", status_code=204)
async def remove_old_score(student_id: int, score_id: int, db: DB, actor: CurrentActor) -> None:
    ensure_staff_mfa(actor)
    if not await _may_add_old(db, actor, student_id):
        raise forbidden()
    s = await get_student_scoped(db, actor, student_id)
    x = await db.get(OldTestScore, score_id)
    if x is None or x.student_id != s.id or x.archived_at is not None:
        raise not_found()
    if x.added_by != actor.id and not await _old_admin(db, actor):
        raise forbidden()
    x.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="student.old_test_remove", entity="student", entity_id=s.id,
                      branch_id=s.branch_id, ip=actor.ip, before={"test": x.title, "score": x.score})
    from app.services.certificates import on_old_final
    await on_old_final(db, x, actor.id)  # its certificate is revoked
    await db.commit()


__all__ = ["router", "Lead"]
