"""Group tests (owner, 25.11.2026): a test from the level's bank is planned for a group's lesson; at the lesson the
teacher starts it with a timer and the students take it online, each with the questions in his own order, one by
one and without going back. Leaving the page annuls the attempt until the teacher restores it. Score and time go
to the student's history; inside the test the students are ranked by score, then by time.

Everything that decides the result lives on the server: the order, the timer, the score. Correct answers are never
sent to a test taker."""
import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.permissions import NETWORK, OWN
from app.core.ratelimit import client_ip, hit
from app.core.schemas import In
from app.models import Attempt, Group, GroupMember, Lesson, Question, Student, Test, TestSession, User
from app.models.learning import LessonStatus
from app.modules.assessment import engine
from app.modules.assessment.router import Answer, finalize_final, is_right
from app.modules.portal.access import portal_student
from app.modules.students.scope import get_student_scoped
from app.services import crm, retention
from app.services.clock import local, now, today

router = APIRouter(tags=["tests"])
KINDS = ("progress", "final")


# ---------- shared ----------
_questions = engine.questions
_close = engine.close


def _in(ts: TestSession):
    """The attempts taken in this session: started here or continued here on the other day."""
    return or_(Attempt.session_id == ts.id, Attempt.session_ids.contains([ts.id]))


async def _view(db: DB, ts: TestSession):
    """(the whole test, the test as this day sees it, all its questions)."""
    t = await db.get(Test, ts.test_id)
    return t, engine.scoped(t, ts.part_ids, ts.time_limit_min), await _questions(db, t.id)


def _whole(t: Test, ts: TestSession) -> bool:
    return not ts.part_ids or not t.parts or set(ts.part_ids) >= {p["id"] for p in t.parts}


async def _expire(db: DB, ts: TestSession) -> None:
    """Time is up: whoever has not finished is finished with what he answered."""
    if ts.status != "running" or ts.ends_at is None or now() < ts.ends_at:
        return
    await _finish(db, ts, ts.ends_at)


# Owner, 28.11.2026: a result below this share of the test's points (a test is 100 points) is the red zone.
THRESHOLDS = {"progress": 67, "final": 60}


def _percent(score: int, max_score: int) -> float:
    return round(100 * score / max_score, 1) if max_score else 0.0


async def _summary(db: DB, ts: TestSession) -> None:
    """Once, when the test is over and every answer is checked: the methodist gets how many students are below the
    threshold, with the link to the results."""
    t = await db.get(Test, ts.test_id)
    if ts.status != "finished" or ts.summary_at is not None or t.kind not in THRESHOLDS:
        return
    await db.flush()
    attempts = list(await db.scalars(select(Attempt).where(_in(ts))))
    if any(a.status == "partial" for a in attempts) and not any(a.status == "done" for a in attempts):
        return  # day 1 of two: the summary comes after the day that completes the test
    if any(a.status == "needs_review" for a in attempts):
        return
    from app.services import retention

    ts.summary_at = now()
    done = [a for a in attempts if a.status == "done"]
    if not done:
        return
    limit, top = THRESHOLDS[t.kind], sum(q.points for q in await _questions(db, t.id))
    low = [a for a in done if _percent(a.score, top) < limit]
    names = list(await db.scalars(select(Student.full_name).where(Student.id.in_([a.student_id for a in low])).order_by(Student.full_name)))
    g = await db.get(Group, ts.group_id)
    avg = round(sum(_percent(a.score, top) for a in done) / len(done))
    body = f"Ниже порога {limit}: {len(low)} из {len(done)}. Средний результат: {avg}." + (f" {', '.join(names)[:300]}" if names else "")
    for uid in await retention.methodists(db, ts.branch_id):
        await crm.alert(db, uid, "test", f"Результаты теста: {t.title}, группа {g.name}", body=body, link=f"/tests/sessions/{ts.id}")
    if t.kind == "final" and g is not None and g.level_id:
        # owner 17.12.2026: after the final the methodist moves the group to the next level («Изменить уровень»)
        from app.models import Level
        from app.services import group_levels

        lv = await db.get(Level, t.level_id or g.level_id)
        await group_levels.ask_methodist(db, g, lv.name if lv else "уровень", local(ts.finished_at or now()).date())


async def expire_all(db) -> int:
    """Group tests still «идёт» a quarter of an hour after their time ran out (the teacher never came back to the page)."""
    n = 0
    for ts in list(await db.scalars(select(TestSession).where(TestSession.status == "running", TestSession.ends_at.is_not(None), TestSession.archived_at.is_(None),
                                                               TestSession.ends_at < now() - timedelta(minutes=15)).with_for_update())):
        await _expire(db, ts)
        n += 1
    return n


async def _finish(db: DB, ts: TestSession, at: datetime) -> None:
    _, v, qs = await _view(db, ts)
    for a in await db.scalars(select(Attempt).where(Attempt.session_id == ts.id, Attempt.finished_at.is_(None),
                                                    Attempt.status != "partial")):
        await _close(db, a, v, qs, at)
    ts.status, ts.finished_at = "finished", at
    await db.flush()
    await _summary(db, ts)


def _visible(actor: Actor):
    return TestSession.archived_at.is_(None) & _scope(actor)


def _scope(actor: Actor):
    scope = actor.scope("tests", "view")
    if scope == NETWORK:
        return TestSession.id.is_not(None)
    if scope == OWN:
        mine = select(Group.id).where(Group.teacher_id == actor.id)
        subs = select(Lesson.id).where(or_(Lesson.teacher_id == actor.id, Lesson.actual_teacher_id == actor.id))
        return or_(TestSession.group_id.in_(mine), TestSession.lesson_id.in_(subs))
    return TestSession.branch_id.in_(actor.branch_ids or {-1})


async def _get(db: DB, actor: Actor, session_id: int, lock: bool = False) -> TestSession:
    q = select(TestSession).where(TestSession.id == session_id, _visible(actor))
    ts = await db.scalar(q.with_for_update() if lock else q)
    if ts is None:
        raise not_found("Тест группы")
    await _expire(db, ts)
    return ts


async def _brief(db: DB, rows: list[TestSession]) -> list[dict]:
    out = []
    for ts in rows:
        t = await db.get(Test, ts.test_id)
        g = await db.get(Group, ts.group_id)
        lesson = await db.get(Lesson, ts.lesson_id) if ts.lesson_id else None
        names = list(await db.scalars(select(Student.full_name).where(Student.id.in_(ts.student_ids)).order_by(Student.full_name))) if ts.student_ids else []
        day = None
        if ts.part_ids and t.parts:
            day = 1 if set(ts.part_ids) == set(engine.day_parts(t, 1)) else 2 if set(ts.part_ids) == set(engine.day_parts(t, 2)) else 0
        out.append({"day": day, "part_ids": ts.part_ids, "student_ids": ts.student_ids, "student_names": names,
                    "id": ts.id, "test_id": t.id, "title": t.title, "kind": t.kind, "group_id": g.id, "group_name": g.name,
                    "lesson_id": ts.lesson_id, "lesson_at": lesson.starts_at if lesson else None, "status": ts.status,
                    "time_limit_min": ts.time_limit_min, "started_at": ts.started_at, "ends_at": ts.ends_at,
                    "finished_at": ts.finished_at, "token": ts.token})
    return out


def rank(rows: list[dict]) -> None:
    """Place inside the test: more points first, equal points by the shorter time. Annulled attempts have no place."""
    done = sorted((r for r in rows if r["status"] in ("done", "needs_review")), key=lambda r: (-r["score"], r["duration_sec"] or 0))
    for i, r in enumerate(done, 1):
        r["place"] = i


# ---------- staff: plan, run, watch ----------
class PlanIn(In):
    group_id: int = Field(ge=1)
    test_id: int = Field(ge=1)
    lesson_id: int | None = Field(None, ge=1)  # none: an open test by link, not tied to a lesson
    day: int | None = Field(None, ge=1, le=2)  # owner 18.12.2026: 1 = Grammar + Vocabulary, 2 = the rest; none = the whole test
    student_ids: list[int] | None = Field(None, max_length=60)  # chosen students (who missed the test); none = the group


@router.get("/test-sessions")
async def list_sessions(db: DB, actor: Actor = require("tests", "view"), group_id: int | None = Query(None, ge=1),
                        active: bool = False) -> list[dict]:
    q = select(TestSession).where(_visible(actor))
    if group_id:
        q = q.where(TestSession.group_id == group_id)
    if active:
        q = q.where(TestSession.status != "finished")
    rows = list(await db.scalars(q.order_by(TestSession.id.desc()).limit(200)))
    for ts in rows:
        await _expire(db, ts)
    await db.commit()
    return await _brief(db, rows)


@router.post("/test-sessions", status_code=201)
async def plan(body: PlanIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """«Запланировать тест»: the group, a progress or final test of the group's level, the lesson it is held at."""
    from app.modules.academics.router import _get_group

    g = await _get_group(db, actor, body.group_id)
    if g.archived_at is not None:
        raise bad_request("Группа завершена")
    t = await db.get(Test, body.test_id)
    if t is None or t.archived_at is not None or t.kind not in KINDS:
        raise not_found("Тест")
    if t.level_id != g.level_id:
        raise bad_request("Тест другого уровня")
    if not await _questions(db, t.id):
        raise bad_request("В тесте ещё нет вопросов")
    part_ids = None
    if body.day:
        part_ids = engine.day_parts(t, body.day)
        if not t.parts or not part_ids:
            raise bad_request("Этот тест нельзя разделить на два дня")
    student_ids = None
    if body.student_ids:
        student_ids = sorted(set(body.student_ids))
        ok = set(await db.scalars(select(GroupMember.student_id).where(GroupMember.group_id == g.id, GroupMember.student_id.in_(student_ids))))
        if ok != set(student_ids):
            raise bad_request("Выберите учеников этой группы")
    lesson = await db.get(Lesson, body.lesson_id) if body.lesson_id else None
    same = select(TestSession.id).where(TestSession.test_id == t.id, TestSession.status != "finished", TestSession.student_ids.is_(None),
                                        TestSession.part_ids.is_(None) if part_ids is None else TestSession.part_ids == part_ids)
    if body.lesson_id:
        if lesson is None or lesson.group_id != g.id or lesson.status == LessonStatus.CANCELLED:
            raise bad_request("Выберите урок этой группы")
        if student_ids is None and await db.scalar(same.where(TestSession.lesson_id == lesson.id)):
            raise conflict("На этот урок тест уже запланирован")
    elif student_ids is None and await db.scalar(same.where(TestSession.group_id == g.id, TestSession.lesson_id.is_(None))):
        raise conflict("Этот тест для группы уже создан")
    minutes = engine.DAY_MINUTES if part_ids else t.time_limit_min or 60
    ts = TestSession(test_id=t.id, group_id=g.id, lesson_id=lesson.id if lesson else None, branch_id=g.branch_id, part_ids=part_ids,
                     student_ids=student_ids, time_limit_min=minutes, created_by=actor.id, token=secrets.token_urlsafe(18))
    db.add(ts)
    await db.flush()
    teacher_id = (lesson.actual_teacher_id or lesson.teacher_id) if lesson else g.teacher_id
    if teacher_id and teacher_id != actor.id:
        from app.services.clock import local
        when = f" {local(lesson.starts_at):%d.%m в %H:%M}" if lesson else ""
        await crm.alert(db, teacher_id, "test", f"{g.name}: {t.title}{when}",
                        body="Тест создан для вашей группы. Запустите его и дайте ученикам ссылку.", link=f"/tests/sessions/{ts.id}")
    await write_audit(db, actor_id=actor.id, action="test.plan", entity="test_session", entity_id=ts.id, branch_id=g.branch_id,
                      ip=actor.ip, after={"group_id": g.id, "test_id": t.id, "lesson_id": ts.lesson_id, "day": body.day, "students": student_ids})
    await db.commit()
    return (await _brief(db, [ts]))[0]


@router.delete("/test-sessions/{session_id}", status_code=204)
async def unplan(session_id: int, db: DB, actor: Actor = require("tests", "review")) -> None:
    """A planned test is removed. Owner, 22.12.2026: the methodist (and the owner) also delete a test that was held or is
    running: it is closed and hidden from every list, the pupils' answers and scores stay in their cards."""
    ts = await _get(db, actor, session_id, lock=True)
    if ts.status == "planned":
        await write_audit(db, actor_id=actor.id, action="test.unplan", entity="test_session", entity_id=ts.id, branch_id=ts.branch_id, ip=actor.ip)
        await db.delete(ts)
        await db.commit()
        return
    if not (actor.is_owner or await retention.is_methodist(db, actor.id)):
        raise forbidden("Удалить проведённый тест может методист")
    if ts.status == "running":
        await _finish(db, ts, now())
    ts.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="test.delete", entity="test_session", entity_id=ts.id, branch_id=ts.branch_id, ip=actor.ip)
    await db.commit()


@router.get("/test-sessions/{session_id}")
async def session(session_id: int, db: DB, actor: Actor = require("tests", "view")) -> dict:
    ts = await _get(db, actor, session_id)
    await db.commit()
    lesson = await db.get(Lesson, ts.lesson_id) if ts.lesson_id else None
    day = (lesson.starts_at if lesson else ts.created_at).date()
    total = len(await _questions(db, ts.test_id))
    if ts.student_ids:
        students = list(await db.scalars(select(Student).where(Student.id.in_(ts.student_ids)).order_by(Student.full_name)))
    else:
        students = list(await db.scalars(
            select(Student).join(GroupMember, GroupMember.student_id == Student.id)
            .where(GroupMember.group_id == ts.group_id, GroupMember.joined_on <= day,
                   or_(GroupMember.left_on.is_(None), GroupMember.left_on > day)).order_by(Student.full_name)))
    attempts = {a.student_id: a for a in await db.scalars(select(Attempt).where(_in(ts)))}
    extra = [sid for sid in attempts if sid not in {s.id for s in students}]
    if extra:
        students += list(await db.scalars(select(Student).where(Student.id.in_(extra))))
    rows = []
    t = await db.get(Test, ts.test_id)
    top, limit = sum(q.points for q in await _questions(db, t.id)), THRESHOLDS.get(t.kind)
    for s in students:
        a = attempts.get(s.id)
        low = bool(a and a.status == "done" and limit is not None and _percent(a.score, top) < limit)
        rows.append({"low": low, "percent": _percent(a.score, top) if a and a.finished_at else None, "student_id": s.id, "full_name": s.full_name, "has_login": s.user_id is not None, "attempt_id": a.id if a else None,
                     "status": a.status if a else "none", "answered": len(a.answers or {}) if a else 0,
                     "score": a.score if a and a.finished_at else None, "duration_sec": a.duration_sec if a else None,
                     "voided_at": a.voided_at if a else None, "restores": a.restores if a else 0, "place": None,
                     "leaves": a.leaves if a else 0, "away": bool(a and a.left_at),
                     "part_score": a.score if a and a.status == "partial" else None})
    rank(rows)
    return {**(await _brief(db, [ts]))[0], "max_score": top, "questions": total, "threshold": limit,
            "low": sum(1 for r in rows if r["low"]), "checked": sum(1 for r in rows if r["status"] == "done"),
            "now": now(), "can_run": actor.can("tests", "review"), "rows": rows,
            "can_delete": actor.is_owner or await retention.is_methodist(db, actor.id),
            "suggested_min": (engine.DAY_MINUTES if ts.part_ids else engine.total_minutes(t) + 5) if t.parts else None}


class StartIn(In):
    time_limit_min: int = Field(default=60, ge=5, le=300)


@router.post("/test-sessions/{session_id}/start")
async def start(session_id: int, body: StartIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """The teacher starts the test at the lesson; the timer (60 min unless changed) runs for everyone from now."""
    ts = await _get(db, actor, session_id, lock=True)
    if ts.status != "planned":
        raise conflict("Тест уже запущен")
    ts.status, ts.started_at, ts.time_limit_min = "running", now(), body.time_limit_min
    ts.ends_at = ts.started_at + timedelta(minutes=body.time_limit_min)
    t = await db.get(Test, ts.test_id)
    day = today()
    who = select(Student.user_id).join(GroupMember, GroupMember.student_id == Student.id).where(
        GroupMember.group_id == ts.group_id, GroupMember.joined_on <= day,
        or_(GroupMember.left_on.is_(None), GroupMember.left_on > day), Student.user_id.is_not(None))
    if ts.student_ids:
        who = select(Student.user_id).where(Student.id.in_(ts.student_ids), Student.user_id.is_not(None))
    for uid in await db.scalars(who):
        await crm.alert(db, uid, "test", f"Начался тест: {t.title}", body="Откройте тест и начните.", link=f"/portal/test/{ts.id}")
    await write_audit(db, actor_id=actor.id, action="test.start", entity="test_session", entity_id=ts.id, branch_id=ts.branch_id,
                      ip=actor.ip, after={"minutes": body.time_limit_min})
    await db.commit()
    return await session(session_id, db, actor)


@router.post("/test-sessions/{session_id}/finish")
async def finish(session_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    ts = await _get(db, actor, session_id, lock=True)
    if ts.status == "running":
        await _finish(db, ts, now())
        await write_audit(db, actor_id=actor.id, action="test.finish", entity="test_session", entity_id=ts.id, branch_id=ts.branch_id, ip=actor.ip)
    await db.commit()
    return await session(session_id, db, actor)


class RestoreIn(In):
    student_id: int = Field(ge=1)


@router.post("/test-sessions/{session_id}/restore")
async def restore(session_id: int, body: RestoreIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """«Восстановить»: an annulled attempt goes on from where it stopped. The test's own end was not moved."""
    ts = await _get(db, actor, session_id, lock=True)
    if ts.status != "running":
        raise conflict("Тест не идёт")
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == body.student_id).with_for_update())
    if a is None or a.finished_at is not None or a.status not in ("void", "in_progress"):
        raise bad_request("Эта попытка не аннулирована")
    if a.status == "void":
        engine.restore(a, now())
    a.access_key = None  # by the link the pupil picks his name again and goes on, also from another phone
    await write_audit(db, actor_id=actor.id, action="test.restore", entity="attempt", entity_id=a.id, branch_id=ts.branch_id,
                      ip=actor.ip, after={"student_id": a.student_id, "restores": a.restores})
    await db.commit()
    return await session(session_id, db, actor)


@router.post("/test-sessions/{session_id}/count")
async def count_void(session_id: int, body: RestoreIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """«Засчитать» (owner, 10.12.2026): after the test an annulled attempt is taken as it was saved and goes on to checking."""
    ts = await _get(db, actor, session_id, lock=True)
    if ts.status != "finished":
        raise conflict("Тест ещё идёт: нажмите «Восстановить»")
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == body.student_id).with_for_update())
    if a is None or a.status != "void":
        raise bad_request("Эта попытка не аннулирована")
    _, v, qs = await _view(db, ts)
    a.status = "in_progress"
    await engine.close(db, a, v, qs, a.finished_at or ts.finished_at or now())
    await write_audit(db, actor_id=actor.id, action="test.accept_void", entity="attempt", entity_id=a.id, branch_id=ts.branch_id,
                      ip=actor.ip, after={"student_id": a.student_id, "status": a.status})
    await db.commit()
    return await session(session_id, db, actor)


# ---------- the student takes it ----------
async def _mine(db: DB, actor: Actor, session_id: int, student_id: int, lock: bool = False) -> tuple[TestSession, Student]:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    q = select(TestSession).where(TestSession.id == session_id)
    ts = await db.scalar(q.with_for_update() if lock else q)
    if ts is None:
        raise not_found("Тест")
    member = await db.scalar(select(GroupMember.id).where(GroupMember.group_id == ts.group_id, GroupMember.student_id == s.id,
                                                          GroupMember.left_on.is_(None)))
    if ts.student_ids and s.id not in ts.student_ids:
        member = None
    mine = await db.scalar(select(Attempt.id).where(Attempt.session_id == ts.id, Attempt.student_id == s.id))
    if member is None and mine is None:
        raise not_found("Тест")
    await _expire(db, ts)
    return ts, s


async def _state(db: DB, ts: TestSession, s: Student) -> dict:
    full, t, _ = await _view(db, ts)
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id))
    out = {"id": ts.id, "title": t.title, "status": ts.status, "ends_at": ts.ends_at, "now": now(), "time_limit_min": ts.time_limit_min,
           "attempt": None, "question": None}
    qs = await _questions(db, t.id)
    if t.parts:
        out["outline"] = engine.outline(t, qs)
    if a is None:
        return out
    order = a.q_order or []
    out["attempt"] = {"id": a.id, "status": a.status, "position": a.position, "total": len(t.parts) if t.parts else len(order),
                      "score": a.score if a.finished_at and a.status != "needs_review" else None,
                      "max_score": None, "duration_sec": a.duration_sec}
    if a.finished_at:
        out["attempt"]["max_score"] = sum(q.points for q in await _questions(db, t.id))
    out["attempt"]["leaves"], out["attempt"]["free_leaves"] = a.leaves, engine.LEAVE_FREE
    out["stage"] = engine.stage_state(a, t, qs, ts.ends_at) if ts.status == "running" else None
    if not t.parts and a.status == "in_progress" and ts.status == "running" and a.position < len(order):
        q = await db.get(Question, order[a.position])
        out["question"] = {"id": q.id, "kind": q.kind, "text": q.text, "options": q.options or []}
    return out


@router.get("/portal/tests")
async def my_tests(db: DB, actor: CurrentActor, student_id: int = Query(ge=1)) -> list[dict]:
    """Tests of the student's groups that are running now or planned for today."""
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    gids = select(GroupMember.group_id).where(GroupMember.student_id == s.id, GroupMember.left_on.is_(None))
    rows = list(await db.scalars(select(TestSession).where(TestSession.group_id.in_(gids), TestSession.status != "finished", TestSession.archived_at.is_(None))
                                 .order_by(TestSession.id)))
    out = []
    for ts in rows:
        await _expire(db, ts)
        if ts.status == "finished":
            continue
        if ts.student_ids and s.id not in ts.student_ids:
            continue
        t = await db.get(Test, ts.test_id)
        a = await db.scalar(select(Attempt.status).where(Attempt.session_id == ts.id, Attempt.student_id == s.id))
        out.append({"id": ts.id, "title": t.title, "status": ts.status, "ends_at": ts.ends_at, "my_status": a})
    await db.commit()
    return out


async def _lapse(db: DB, ts: TestSession, s: Student) -> Attempt | None:
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id).with_for_update())
    if a is not None and ts.status == "running":
        await _back(db, ts, s, a)
        _, t, qs = await _view(db, ts)
        if t.parts:
            await engine.lapse(db, a, t, qs, now())
    return a


async def _back(db: DB, ts: TestSession, s: Student, a: Attempt) -> None:
    """The page is back after a leave: within the grace the test goes on, else it is annulled (and the teacher told)."""
    if engine.back(a, now()):
        await _tell_teacher(db, ts, s)


class WhoIn(In):
    student_id: int = Field(ge=1)


@router.get("/portal/tests/{session_id}")
async def my_state(session_id: int, db: DB, actor: CurrentActor, student_id: int = Query(ge=1)) -> dict:
    ts, s = await _mine(db, actor, session_id, student_id)
    await _lapse(db, ts, s)
    await db.commit()
    return await _state(db, ts, s)


async def _begin(db: DB, ts: TestSession, s: Student) -> Attempt:
    """The student opens the test; the clock of the first stage starts for him now."""
    if ts.status != "running":
        raise conflict("Тест ещё не начался" if ts.status == "planned" else "Тест закончен")
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id))
    if a is None:
        # the other day of a two-day test (or a make-up): the same attempt goes on with this day's stages
        prev = await db.scalar(select(Attempt).where(Attempt.test_id == ts.test_id, Attempt.student_id == s.id,
                                                     Attempt.status == "partial", Attempt.trial.is_(False)).with_for_update())
        if prev is not None:
            t = await db.get(Test, ts.test_id)
            mine = set(ts.part_ids or [p["id"] for p in t.parts or []])
            if mine & set(prev.parts_done or []):
                raise conflict("Эту часть теста ученик уже сдал")
            prev.session_id, prev.session_ids = ts.id, [*(prev.session_ids or []), ts.id]
            prev.status, prev.position, prev.part_started_at, prev.left_at, prev.access_key = "in_progress", 0, now(), None, None
            return prev
        # the same order for everyone (owner, 25.11.2026: no shuffling)
        ids = [q.id for q in await _questions(db, ts.test_id)]
        a = Attempt(test_id=ts.test_id, session_id=ts.id, session_ids=[ts.id], student_id=s.id, user_id=s.user_id, branch_id=s.branch_id,
                    answers={}, q_order=ids, position=0, started_at=now(), part_started_at=now(), status="in_progress", taker_name=s.full_name)
        db.add(a)
    return a


@router.post("/portal/tests/{session_id}/begin")
async def begin(session_id: int, body: WhoIn, db: DB, actor: CurrentActor) -> dict:
    ts, s = await _mine(db, actor, session_id, body.student_id, lock=True)
    await _begin(db, ts, s)
    await db.commit()
    return await _state(db, ts, s)


class AnswerIn(In):
    student_id: int = Field(ge=1)
    question_id: int = Field(ge=1)
    answer: Answer


async def _answer(db: DB, ts: TestSession, s: Student, question_id: int, v) -> None:
    """One question at a time, in the student's order; an answered question cannot be opened again."""
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id).with_for_update())
    if a is None or ts.status != "running" or a.status != "in_progress" or (await db.get(Test, ts.test_id)).parts:
        return
    order = a.q_order or []
    if a.position >= len(order) or order[a.position] != question_id:
        raise conflict("Этот вопрос уже пройден")
    q = await db.get(Question, question_id)
    if q.kind == "text":
        if not isinstance(v, str) or not v.strip():
            raise bad_request("Напишите ответ")
        v = v.strip()
    else:
        picked = sorted(set(v)) if isinstance(v, list) else [v] if isinstance(v, int) else []
        if not picked or any(i >= len(q.options or []) for i in picked) or (q.kind == "single" and len(picked) != 1):
            raise bad_request("Выберите ответ")
        v = picked
    a.answers = {**(a.answers or {}), str(q.id): v}
    a.position += 1
    if a.position >= len(order):
        await _close(db, a, await db.get(Test, ts.test_id), await _questions(db, ts.test_id), now())


@router.post("/portal/tests/{session_id}/answer")
async def answer(session_id: int, body: AnswerIn, db: DB, actor: CurrentActor) -> dict:
    ts, s = await _mine(db, actor, session_id, body.student_id, lock=True)
    await _answer(db, ts, s, body.question_id, body.answer)
    await db.commit()
    return await _state(db, ts, s)


async def _leave(db: DB, ts: TestSession, s: Student) -> None:
    """The student left the test page (another tab, minimised): the attempt is annulled until the teacher restores it."""
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id).with_for_update())
    if a is not None and ts.status == "running" and a.status == "in_progress" and engine.leave(a, now()):
        await _tell_teacher(db, ts, s)


async def _tell_teacher(db: DB, ts: TestSession, s: Student) -> None:
    lesson = await db.get(Lesson, ts.lesson_id) if ts.lesson_id else None
    g = await db.get(Group, ts.group_id)
    teacher_id = (lesson.actual_teacher_id or lesson.teacher_id) if lesson else g.teacher_id
    if teacher_id and await db.get(User, teacher_id):
        await crm.alert(db, teacher_id, "test", f"{s.full_name} вышел из теста", body="Попытка аннулирована. Можно восстановить.",
                        link=f"/tests/sessions/{ts.id}")


@router.post("/portal/tests/{session_id}/leave")
async def leave(session_id: int, body: WhoIn, db: DB, actor: CurrentActor) -> dict:
    ts, s = await _mine(db, actor, session_id, body.student_id, lock=True)
    await _leave(db, ts, s)
    await db.commit()
    return await _state(db, ts, s)


class SaveIn(In):
    student_id: int = Field(ge=1)
    part_id: str = Field(min_length=1, max_length=16)
    answers: dict[str, list[int] | str | None] = Field(default={}, max_length=300)
    final: bool = False
    goto: int | None = Field(None, ge=0, le=200)
    finish: bool = False


async def _save(db: DB, ts: TestSession, s: Student, part_id: str, answers: dict, final: bool, goto: int | None = None,
                finish: bool = False) -> None:
    """The answers of one stage (a test without stages is one stage «all»); `goto` opens another stage, `finish` ends the test."""
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id).with_for_update())
    _, t, qs = await _view(db, ts)
    if a is not None and ts.status == "running":
        await _back(db, ts, s, a)
        await engine.save(db, a, t, qs, part_id, answers, final, now(), goto, finish)


@router.post("/portal/tests/{session_id}/save")
async def save_stage(session_id: int, body: SaveIn, db: DB, actor: CurrentActor) -> dict:
    ts, s = await _mine(db, actor, session_id, body.student_id, lock=True)
    await _save(db, ts, s, body.part_id, body.answers, body.final, body.goto, body.finish)
    await db.commit()
    return await _state(db, ts, s)


async def _read_video(file: UploadFile) -> bytes:
    data = await file.read(engine.VIDEO_MAX + 1)
    if len(data) > engine.VIDEO_MAX:
        raise bad_request("Видео слишком большое")
    return data


async def _video(db: DB, ts: TestSession, s: Student, question_id: int, file: UploadFile) -> None:
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == s.id).with_for_update())
    _, t, qs = await _view(db, ts)
    if a is None or ts.status != "running" or not t.parts:
        raise conflict("Тест не идёт")
    await _back(db, ts, s, a)
    await engine.save_video(db, a, t, qs, question_id, file.content_type or "", await _read_video(file), now())


@router.post("/portal/tests/{session_id}/video")
async def save_video(session_id: int, db: DB, actor: CurrentActor, student_id: int = Form(ge=1), question_id: int = Form(ge=1),
                     file: UploadFile = File(...)) -> dict:
    ts, s = await _mine(db, actor, session_id, student_id, lock=True)
    await _video(db, ts, s, question_id, file)
    await db.commit()
    return await _state(db, ts, s)


# ---------- an open test by link (owner, 03.12.2026): no account, the pupil picks his name from the group's list ----------
# The link is the teacher's to hand out. The first browser that starts under a name holds that attempt's key; nobody
# else can go on under this name until the teacher presses «Восстановить».
def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _members(ts: TestSession):
    if ts.student_ids:
        return select(Student).where(Student.id.in_(ts.student_ids))
    day = today()
    return (select(Student).join(GroupMember, GroupMember.student_id == Student.id)
            .where(GroupMember.group_id == ts.group_id, GroupMember.joined_on <= day,
                   or_(GroupMember.left_on.is_(None), GroupMember.left_on > day)))


async def _open(db: DB, token: str, lock: bool = False) -> TestSession:
    q = select(TestSession).where(TestSession.token == token) if 16 <= len(token) <= 40 else None
    ts = await db.scalar(q.with_for_update() if lock else q) if q is not None else None
    if ts is None:
        raise not_found("Тест")
    await _expire(db, ts)
    return ts


async def _keyed(db: DB, token: str, student_id: int, key: str) -> tuple[TestSession, Student]:
    """The pupil's own attempt: the link, his name and the key his browser got at the start."""
    ts = await _open(db, token, lock=True)
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == student_id))
    if a is None or a.access_key is None or not secrets.compare_digest(a.access_key, _hash(key)):
        raise forbidden("Доступ к тесту закрыт")
    return ts, await db.get(Student, student_id)


class OpenWho(In):
    student_id: int = Field(ge=1)
    key: str = Field(min_length=16, max_length=80)


@router.get("/public/group-tests/{token}")
async def open_test(token: str, request: Request, db: DB) -> dict:
    await hit(f"gt:{client_ip(request)}", 1200, 3600)  # a whole class shares the school Wi-Fi
    ts = await _open(db, token)
    await db.commit()
    t, g = await db.get(Test, ts.test_id), await db.get(Group, ts.group_id)
    taken = {sid: st for sid, st in (await db.execute(select(Attempt.student_id, Attempt.status).where(Attempt.session_id == ts.id))).all()}
    rows = list(await db.scalars(_members(ts).order_by(Student.full_name)))
    return {"title": t.title, "group_name": g.name, "status": ts.status, "now": now(),
            "students": [{"id": s.id, "full_name": s.full_name, "status": taken.get(s.id)} for s in rows]}


class OpenBegin(In):
    student_id: int = Field(ge=1)
    key: str | None = Field(None, max_length=80)


@router.post("/public/group-tests/{token}/begin")
async def open_begin(token: str, body: OpenBegin, request: Request, db: DB) -> dict:
    """«Начать» under the picked name. The answer carries the key this browser goes on with."""
    await hit(f"gt-begin:{client_ip(request)}", 300, 3600)
    ts = await _open(db, token, lock=True)
    s = await db.scalar(_members(ts).where(Student.id == body.student_id))
    a = await db.scalar(select(Attempt).where(Attempt.session_id == ts.id, Attempt.student_id == body.student_id).with_for_update())
    if s is None and a is None:
        raise not_found("Ученик")
    s = s or await db.get(Student, body.student_id)
    key = body.key
    if a is not None and a.access_key is not None:
        if not key or not secrets.compare_digest(a.access_key, _hash(key)):
            raise conflict("Этот ученик уже проходит тест" if a.finished_at is None else "Этот ученик уже прошёл тест")
    else:
        if a is not None and a.finished_at is not None:
            raise conflict("Этот ученик уже прошёл тест")
        a = await _begin(db, ts, s)
        key = secrets.token_urlsafe(24)
        a.access_key = _hash(key)
    await db.commit()
    return {"key": key, "state": await _state(db, ts, s)}


@router.post("/public/group-tests/{token}/state")
async def open_state(token: str, body: OpenWho, db: DB) -> dict:
    ts, s = await _keyed(db, token, body.student_id, body.key)
    await _lapse(db, ts, s)
    await db.commit()
    return await _state(db, ts, s)


class OpenAnswer(OpenWho):
    question_id: int = Field(ge=1)
    answer: Answer


@router.post("/public/group-tests/{token}/answer")
async def open_answer(token: str, body: OpenAnswer, db: DB) -> dict:
    ts, s = await _keyed(db, token, body.student_id, body.key)
    await _answer(db, ts, s, body.question_id, body.answer)
    await db.commit()
    return await _state(db, ts, s)


class OpenSave(OpenWho):
    part_id: str = Field(min_length=1, max_length=16)
    answers: dict[str, list[int] | str | None] = Field(default={}, max_length=300)
    final: bool = False
    goto: int | None = Field(None, ge=0, le=200)
    finish: bool = False


@router.post("/public/group-tests/{token}/save")
async def open_save(token: str, body: OpenSave, db: DB) -> dict:
    ts, s = await _keyed(db, token, body.student_id, body.key)
    await _save(db, ts, s, body.part_id, body.answers, body.final, body.goto, body.finish)
    await db.commit()
    return await _state(db, ts, s)


@router.post("/public/group-tests/{token}/leave")
async def open_leave(token: str, body: OpenWho, db: DB) -> dict:
    ts, s = await _keyed(db, token, body.student_id, body.key)
    await _leave(db, ts, s)
    await db.commit()
    return await _state(db, ts, s)


@router.post("/public/group-tests/{token}/video")
async def open_video(token: str, request: Request, db: DB, student_id: int = Form(ge=1), key: str = Form(min_length=16, max_length=80),
                     question_id: int = Form(ge=1), file: UploadFile = File(...)) -> dict:
    await hit(f"gt-video:{client_ip(request)}", 600, 3600)
    ts, s = await _keyed(db, token, student_id, key)
    await _video(db, ts, s, question_id, file)
    await db.commit()
    return await _state(db, ts, s)


# ---------- «Тестовый режим»: staff take a staged test themselves ----------
def _trial_state(a: Attempt, t: Test, qs: list) -> dict:
    ps = engine.stages(t)
    out = {"id": a.id, "title": t.title, "status": "finished" if a.finished_at else "running", "ends_at": None, "now": now(),
           "time_limit_min": engine.total_minutes(t), "question": None, "outline": engine.outline(t, qs), "trial": True,
           "attempt": {"id": a.id, "status": a.status, "position": a.position, "total": len(ps),
                       "score": a.score if a.finished_at and a.status != "needs_review" else None,
                       "max_score": sum(q.points for q in qs) if a.finished_at else None, "duration_sec": a.duration_sec},
           "stage": engine.stage_state(a, t, qs)}
    return out


async def _trial(db: DB, actor: Actor, attempt_id: int) -> tuple[Attempt, Test, list]:
    a = await db.scalar(select(Attempt).where(Attempt.id == attempt_id, Attempt.trial.is_(True), Attempt.user_id == actor.id).with_for_update())
    if a is None:
        raise not_found("Попытка")
    t = await db.get(Test, a.test_id)
    return a, t, await _questions(db, t.id)


@router.post("/tests/{test_id}/trial", status_code=201)
async def trial_begin(test_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """A staff member takes the test as a student would. Nothing of it reaches students, ratings or pay."""
    t = await db.get(Test, test_id)
    if t is None or t.archived_at is not None or not t.parts:
        raise not_found("Тест")
    qs = await _questions(db, t.id)
    for old in await db.scalars(select(Attempt).where(Attempt.test_id == t.id, Attempt.trial.is_(True), Attempt.user_id == actor.id,
                                                      Attempt.finished_at.is_(None))):
        old.status = "in_progress" if old.status == "void" else old.status
        await engine.close(db, old, t, qs, now())
    me = await db.get(User, actor.id)
    a = Attempt(test_id=t.id, user_id=actor.id, trial=True, answers={}, position=0, started_at=now(), part_started_at=now(),
                status="in_progress", taker_name=me.full_name)
    db.add(a)
    await db.commit()
    return _trial_state(a, t, qs)


@router.get("/test-trials/{attempt_id}")
async def trial_state(attempt_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    a, t, qs = await _trial(db, actor, attempt_id)
    await engine.lapse(db, a, t, qs, now())
    await db.commit()
    return _trial_state(a, t, qs)


class TrialSaveIn(In):
    part_id: str = Field(min_length=1, max_length=16)
    answers: dict[str, list[int] | str | None] = Field(default={}, max_length=300)
    final: bool = False
    goto: int | None = Field(None, ge=0, le=200)
    finish: bool = False


@router.post("/test-trials/{attempt_id}/save")
async def trial_save(attempt_id: int, body: TrialSaveIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    a, t, qs = await _trial(db, actor, attempt_id)
    await engine.save(db, a, t, qs, body.part_id, body.answers, body.final, now(), body.goto, body.finish)
    await db.commit()
    return _trial_state(a, t, qs)


@router.post("/test-trials/{attempt_id}/video")
async def trial_video(attempt_id: int, db: DB, actor: Actor = require("tests", "review"), question_id: int = Form(ge=1),
                      file: UploadFile = File(...)) -> dict:
    a, t, qs = await _trial(db, actor, attempt_id)
    await engine.save_video(db, a, t, qs, question_id, file.content_type or "", await _read_video(file), now())
    await db.commit()
    return _trial_state(a, t, qs)


@router.post("/test-trials/{attempt_id}/leave")
async def trial_leave(attempt_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    a, t, qs = await _trial(db, actor, attempt_id)
    await engine.lapse(db, a, t, qs, now())
    if a.status == "in_progress" and not a.finished_at:
        a.status, a.voided_at = "void", now()
    await db.commit()
    return _trial_state(a, t, qs)


@router.post("/test-trials/{attempt_id}/restore")
async def trial_restore(attempt_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """In the trial the person restores himself: with students it is the teacher's button."""
    a, t, qs = await _trial(db, actor, attempt_id)
    if a.status == "void" and not a.finished_at:
        engine.restore(a, now())
    await db.commit()
    return _trial_state(a, t, qs)


@router.get("/tests/{test_id}/trials")
async def trials(test_id: int, db: DB, actor: Actor = require("tests", "review")) -> list[dict]:
    rows = await db.scalars(select(Attempt).where(Attempt.test_id == test_id, Attempt.trial.is_(True), Attempt.finished_at.is_not(None))
                            .order_by(Attempt.id.desc()).limit(30))
    return [{"id": a.id, "taker": a.taker_name, "status": a.status, "score": a.score, "duration_sec": a.duration_sec,
             "finished_at": a.finished_at} for a in rows]


# ---------- checking: every answer, writing and speaking marked by hand ----------
async def _checked(db: DB, actor: Actor, attempt_id: int, lock: bool = False) -> tuple[Attempt, Test, list]:
    q = select(Attempt).where(Attempt.id == attempt_id)
    a = await db.scalar(q.with_for_update() if lock else q)
    if a is None or not (a.trial or a.student_id):
        raise not_found("Попытка")
    if a.student_id:
        await get_student_scoped(db, actor, a.student_id)
    t = await db.get(Test, a.test_id)
    return a, t, await _questions(db, t.id)


@router.get("/attempts/{attempt_id}/detail")
async def attempt_detail(attempt_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    a, t, qs = await _checked(db, actor, attempt_id)
    return engine.detail(a, t, qs)


class MarksIn(In):
    marks: dict[str, int] = Field(max_length=100)


@router.put("/attempts/{attempt_id}/marks")
async def set_marks(attempt_id: int, body: MarksIn, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """Points for the answers a person checks (writing, speaking). When all of them are marked the result is final."""
    a, t, qs = await _checked(db, actor, attempt_id, lock=True)
    if a.finished_at is None:
        raise conflict("Тест ещё не закончен")
    manual = {str(q.id): q for q in qs if q.kind in ("text", "video")}
    # a typed answer the key did not accept (another spelling, a synonym): the checker may still give the points
    typed = {str(q.id): q for q in qs if q.kind == "input" and is_right(q, (a.answers or {}).get(str(q.id))) is False}
    marks = dict(a.marks or {})
    for k, v in body.marks.items():
        q = manual.get(k) or typed.get(k)
        if q is None or not 0 <= v <= q.points:
            raise bad_request("Баллы больше, чем даёт вопрос")
        marks[k] = v
    a.marks, a.manual_score, a.reviewed_by = marks, sum(marks.values()), actor.id
    a.score = a.auto_score + a.manual_score
    answered = [k for k in manual if (a.answers or {}).get(k)]
    if a.status == "done" and t.kind == "final" and a.student_id:
        from app.services.certificates import on_final_done
        await on_final_done(db, a, t, actor.id)  # a mark changed after the result: the certificate follows the new score
    if a.status == "needs_review" and all(k in marks for k in answered):
        if t.kind == "final" and a.student_id:
            await finalize_final(db, a, t, actor.id)
        else:
            a.status = "done"
        ts = await db.get(TestSession, a.session_id) if a.session_id else None
        if ts is not None:
            await _summary(db, ts)
    await write_audit(db, actor_id=actor.id, action="test.marks", entity="attempt", entity_id=a.id, branch_id=a.branch_id, ip=actor.ip,
                      after={"manual_score": a.manual_score})
    await db.commit()
    return engine.detail(a, t, qs)


@router.get("/attempts/{attempt_id}/video/{question_id}")
async def attempt_video(attempt_id: int, question_id: int, db: DB, actor: Actor = require("tests", "review")) -> FileResponse:
    import os

    a, _, _ = await _checked(db, actor, attempt_id)
    v = (a.answers or {}).get(str(question_id))
    if not isinstance(v, dict) or v.get("video") not in engine.VIDEO_TYPES.values():
        raise not_found("Видео")
    path = engine.video_path(a.id, question_id, v["video"])
    if not os.path.isfile(path):
        raise not_found("Видео")
    return FileResponse(path, media_type="video/webm" if v["video"] == ".webm" else "video/mp4", headers={"Cache-Control": "private, no-store"})


@router.get("/tests/{test_id}/outline")
async def test_outline(test_id: int, db: DB, actor: Actor = require("tests", "review")) -> dict:
    """What a staff member sees before starting a trial run: the stages and their time."""
    t = await db.get(Test, test_id)
    if t is None or t.archived_at is not None or not t.parts:
        raise not_found("Тест")
    return {"title": t.title, **engine.outline(t, await _questions(db, t.id))}


@router.get("/test-media/{name}")
async def test_media(name: str) -> FileResponse:
    """Listening audio of the loaded tests. Not a secret: the same record is played to the whole class."""
    import os

    from app.services.test_import import MEDIA_NAME, media_dir

    path = os.path.join(media_dir(), name)
    if not MEDIA_NAME.fullmatch(name) or not os.path.isfile(path):
        raise not_found("Запись")
    return FileResponse(path, media_type="audio/mpeg" if name.endswith(".mp3") else "audio/mp4", headers={"Cache-Control": "public, max-age=86400"})
