"""Word lists in homework (owner, 11.12.2026): the teacher attaches topics of the level's vocabulary to a homework;
the pupil learns the words (transcription, voice, Russian / Kazakh) and takes a check ONCE: ten questions drawn for
him on the server, the keys never leave it before the check is over."""
import random

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import delete, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.schemas import In
from app.models import GroupMember, Homework, HomeworkVocab, Student, VocabAttempt, VocabTopic
from app.models.identity import UserKind
from app.modules.portal.access import portal_student
from app.services.clock import now
from app.services.coins import award_auto
from app.services.values import setting

router = APIRouter(tags=["vocab"])
QUESTIONS = 10
LEVELS = ("Beginner", "Elementary", "Pre-Intermediate", "Intermediate", "Upper-Intermediate", "Advanced")


def _order(level: str) -> int:
    return LEVELS.index(level) if level in LEVELS else len(LEVELS)


def brief(t: VocabTopic) -> dict:
    return {"id": t.id, "level": t.level, "num": t.num, "title": t.title, "title_ru": t.title_ru, "title_kk": t.title_kk,
            "count": len(t.words or [])}


async def of_homework(db: DB, homework_ids: list[int]) -> dict[int, list[VocabTopic]]:
    out: dict[int, list[VocabTopic]] = {}
    if not homework_ids:
        return out
    rows = (await db.execute(select(HomeworkVocab.homework_id, VocabTopic).join(VocabTopic, VocabTopic.id == HomeworkVocab.topic_id)
                             .where(HomeworkVocab.homework_id.in_(homework_ids)).order_by(HomeworkVocab.id))).all()
    for hid, t in rows:
        out.setdefault(hid, []).append(t)
    return out


# ---------- staff ----------
@router.get("/vocab/topics")
async def topics(db: DB, actor: Actor = require("homework", "view")) -> list[dict]:
    rows = list(await db.scalars(select(VocabTopic)))
    return [brief(t) for t in sorted(rows, key=lambda t: (_order(t.level), t.level, t.num))]


@router.get("/vocab/topics/{topic_id}")
async def topic(topic_id: int, db: DB, actor: Actor = require("homework", "view")) -> dict:
    t = await db.get(VocabTopic, topic_id)
    if t is None:
        raise not_found("Тема")
    return {**brief(t), "page": t.page, "words": t.words}


class TopicsIn(In):
    topic_ids: list[int] = Field(max_length=10)


@router.put("/homework/{homework_id}/vocab")
async def attach(homework_id: int, body: TopicsIn, db: DB, actor: Actor = require("homework", "manage")) -> list[dict]:
    """The topics of a homework. A topic somebody has already been checked on stays."""
    from app.modules.academics.router import _homework_for

    h, g = await _homework_for(db, actor, homework_id, "manage")
    want = list(dict.fromkeys(body.topic_ids))
    found = {t.id for t in await db.scalars(select(VocabTopic).where(VocabTopic.id.in_(want)))} if want else set()
    if found != set(want):
        raise bad_request("Тема словаря не найдена")
    have = set(await db.scalars(select(HomeworkVocab.topic_id).where(HomeworkVocab.homework_id == h.id)))
    drop = have - set(want)
    if drop and await db.scalar(select(VocabAttempt.id).where(VocabAttempt.homework_id == h.id, VocabAttempt.topic_id.in_(drop)).limit(1)):
        raise conflict("По этой теме ученики уже сдавали проверку, убрать её нельзя")
    if drop:
        await db.execute(delete(HomeworkVocab).where(HomeworkVocab.homework_id == h.id, HomeworkVocab.topic_id.in_(drop)))
    for tid in want:
        if tid not in have:
            db.add(HomeworkVocab(homework_id=h.id, topic_id=tid))
    await write_audit(db, actor_id=actor.id, action="homework.vocab", entity="homework", entity_id=h.id, branch_id=g.branch_id,
                      ip=actor.ip, after={"topics": want})
    await db.commit()
    return [brief(t) for t in (await of_homework(db, [h.id])).get(h.id, [])]


@router.get("/homework/{homework_id}/vocab-results")
async def results(homework_id: int, db: DB, actor: Actor = require("homework", "view")) -> dict:
    """Who passed the check of each topic: one row per active member of the group."""
    from app.modules.academics.router import _homework_for

    h, g = await _homework_for(db, actor, homework_id, "view")
    ts = (await of_homework(db, [h.id])).get(h.id, [])
    members = (await db.execute(select(Student.id, Student.full_name).join(GroupMember, GroupMember.student_id == Student.id)
                                .where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None)).order_by(Student.full_name))).all()
    done = {(a.student_id, a.topic_id): a for a in await db.scalars(
        select(VocabAttempt).where(VocabAttempt.homework_id == h.id, VocabAttempt.finished_at.is_not(None)))}
    return {"topics": [brief(t) for t in ts],
            "students": [{"student_id": sid, "full_name": name,
                          "scores": {str(t.id): ({"score": a.score, "total": a.total, "at": a.finished_at}
                                                 if (a := done.get((sid, t.id))) else None) for t in ts}}
                         for sid, name in members]}


# ---------- the pupil's cabinet and the app ----------
async def _mine(db: DB, actor: Actor, student_id: int, homework_id: int, topic_id: int) -> tuple[Student, Homework, VocabTopic]:
    s = await portal_student(db, actor, student_id)
    h = await db.get(Homework, homework_id)
    ok = h is not None and h.archived_at is None and await db.scalar(
        select(GroupMember.id).where(GroupMember.group_id == h.group_id, GroupMember.student_id == s.id, GroupMember.left_on.is_(None)))
    t = ok and await db.scalar(select(VocabTopic).join(HomeworkVocab, HomeworkVocab.topic_id == VocabTopic.id)
                               .where(HomeworkVocab.homework_id == h.id, VocabTopic.id == topic_id))
    if not t:
        raise not_found("Слова")
    return s, h, t


def _state(a: VocabAttempt | None) -> dict:
    return {"done": bool(a and a.finished_at), "started": a is not None, "score": a.score if a else None,
            "total": a.total if a and a.finished_at else None}


async def for_student(db: DB, student_id: int, homework_ids: list[int]) -> dict[int, list[dict]]:
    """The word topics of the pupil's homework with the state of his check."""
    by_hw = await of_homework(db, homework_ids)
    if not by_hw:
        return {}
    mine = {(a.homework_id, a.topic_id): a for a in await db.scalars(
        select(VocabAttempt).where(VocabAttempt.student_id == student_id, VocabAttempt.homework_id.in_(list(by_hw))))}
    return {hid: [{**brief(t), **_state(mine.get((hid, t.id)))} for t in ts] for hid, ts in by_hw.items()}


@router.get("/portal/students/{student_id}/homework/{homework_id}/vocab/{topic_id}")
async def words(student_id: int, homework_id: int, topic_id: int, db: DB, actor: CurrentActor) -> dict:
    s, h, t = await _mine(db, actor, student_id, homework_id, topic_id)
    a = await db.scalar(select(VocabAttempt).where(VocabAttempt.homework_id == h.id, VocabAttempt.topic_id == t.id,
                                                   VocabAttempt.student_id == s.id))
    return {**brief(t), "words": t.words, **_state(a), "questions": min(QUESTIONS, len(_usable(t.words))),
            "review": _review(a) if a and a.finished_at else None}


def _usable(words: list) -> list[dict]:
    return [w for w in words or [] if isinstance(w, dict) and (w.get("en") or "").strip()]


def draw(words: list, rnd: random.Random) -> list[dict]:
    """Ten questions of three kinds; each keeps its key (`right`) on the server."""
    pool = _usable(words)
    with_tr = [w for w in pool if w.get("ru") or w.get("kk")]
    out = []
    for i, w in enumerate(rnd.sample(pool, min(QUESTIONS, len(pool)))):
        kinds = ["audio"] if not (w.get("ru") or w.get("kk")) or len(with_tr) < 2 else ["en2tr", "tr2en", "audio"]
        kind = kinds[i % len(kinds)]
        others = [x for x in (with_tr if kind == "en2tr" else pool) if x is not w and x.get("en") != w.get("en")]
        opts = rnd.sample(others, min(3, len(others))) + [w]
        rnd.shuffle(opts)
        out.append({"kind": kind, "en": w.get("en"), "ipa": w.get("ipa"), "ru": w.get("ru"), "kk": w.get("kk"),
                    "options": [{"en": o.get("en"), "ru": o.get("ru"), "kk": o.get("kk")} for o in opts], "right": opts.index(w)})
    return out


def _public(q: dict) -> dict:
    """What the taker gets: no key, and no more of the word than the question shows."""
    if q["kind"] == "en2tr":
        return {"kind": "en2tr", "en": q["en"], "ipa": q["ipa"], "options": [{"ru": o["ru"], "kk": o["kk"]} for o in q["options"]]}
    if q["kind"] == "tr2en":
        return {"kind": "tr2en", "ru": q["ru"], "kk": q["kk"], "options": [{"en": o["en"]} for o in q["options"]]}
    return {"kind": "audio", "say": q["en"], "options": [{"en": o["en"]} for o in q["options"]]}


def _review(a: VocabAttempt) -> list[dict]:
    ans = a.answers or []
    return [{"en": q["en"], "ru": q["ru"], "kk": q["kk"], "ok": i < len(ans) and ans[i] == q["right"]} for i, q in enumerate(a.questions)]


class StartIn(In):
    student_id: int


@router.post("/portal/homework/{homework_id}/vocab/{topic_id}/start")
async def start(homework_id: int, topic_id: int, body: StartIn, db: DB, actor: CurrentActor) -> dict:
    """Opens the one check. Asked again before the end, it gives the same questions back."""
    if actor.user.kind != UserKind.STUDENT:
        raise forbidden("Проверку слов сдаёт ученик")
    s, h, t = await _mine(db, actor, body.student_id, homework_id, topic_id)
    a = await db.scalar(select(VocabAttempt).where(VocabAttempt.homework_id == h.id, VocabAttempt.topic_id == t.id,
                                                   VocabAttempt.student_id == s.id).with_for_update())
    if a and a.finished_at:
        raise conflict("Проверка уже сдана")
    if a is None:
        qs = draw(t.words, random.SystemRandom())
        if not qs:
            raise bad_request("В теме нет слов")
        a = VocabAttempt(homework_id=h.id, topic_id=t.id, student_id=s.id, questions=qs, total=len(qs))
        db.add(a)
        await db.commit()
    return {"questions": [_public(q) for q in a.questions]}


class FinishIn(In):
    student_id: int
    answers: list[int | None] = Field(max_length=QUESTIONS)


@router.post("/portal/homework/{homework_id}/vocab/{topic_id}/finish")
async def finish(homework_id: int, topic_id: int, body: FinishIn, db: DB, actor: CurrentActor) -> dict:
    if actor.user.kind != UserKind.STUDENT:
        raise forbidden("Проверку слов сдаёт ученик")
    s, h, t = await _mine(db, actor, body.student_id, homework_id, topic_id)
    a = await db.scalar(select(VocabAttempt).where(VocabAttempt.homework_id == h.id, VocabAttempt.topic_id == t.id,
                                                   VocabAttempt.student_id == s.id).with_for_update())
    if a is None:
        raise bad_request("Сначала начните проверку")
    if a.finished_at:
        raise conflict("Проверка уже сдана")
    ans = (list(body.answers) + [None] * a.total)[:a.total]
    a.answers = ans
    a.score = sum(1 for i, q in enumerate(a.questions) if ans[i] == q["right"])
    a.finished_at = now()
    await db.flush()
    need = int(await setting(db, "vocab_pass_percent") or 80)
    coins = a.total > 0 and a.score * 100 >= need * a.total and await award_auto(db, s.id, "vocab", ("vocab_attempt", a.id), f"Слова: {t.title}")
    await db.commit()
    return {"score": a.score, "total": a.total, "coins": bool(coins), "review": _review(a)}
