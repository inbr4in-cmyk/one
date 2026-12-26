"""Owner, 04.12.2026: «О нас» (Word files shown as pages), «Новости и объявления» (everyone is told about a new
one), the student's way through the courses («Моя карта») and the Speaking Club timetable of the student's branch."""

import math
from datetime import date, time, timedelta

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import Field
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.permissions import NETWORK
from app.core.schemas import In
from app.models import (
    AboutDoc, Attendance, Branch, Group, GroupMember, Lesson, Level, NewsPost, PlanItem, Room, ScheduleRule, Student,
    StudentGuardian, User, UserBranch,
)
from app.models.identity import UserKind
from app.models.learning import AttendanceStatus, LessonStatus
from app.modules.portal.access import my_students, portal_student
from app.modules.students.scope import get_student_scoped
from app.services import docx_blocks, files
from app.services.clock import at_local, now, today
from app.services.messaging import notify_user

router = APIRouter(tags=["school"])

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX = 10 * 1024 * 1024
ABOUT_EDIT = ("settings", "edit")
NEWS_EDIT = ("news", "edit")  # the admins and the SMM; a branch scope posts for its own branches only


# ---------- «О нас» ----------
def _about_out(d: AboutDoc, full: bool = True) -> dict:
    return {"id": d.id, "title": d.title, "file_name": d.file_name, "position": d.position, "updated_at": d.updated_at,
            **({"blocks": d.blocks} if full else {})}


async def _read_docx(file: UploadFile) -> tuple[str, list[dict]]:
    name = (file.filename or "").strip()[-200:] or "document.docx"
    if not name.lower().endswith(".docx"):
        raise bad_request("Нужен файл Word (.docx)")
    data = await file.read(MAX_DOCX + 1)
    if len(data) > MAX_DOCX:
        raise bad_request("Файл больше 10 МБ")
    try:
        return name, docx_blocks.parse(data)
    except docx_blocks.BadDocx as e:
        raise bad_request(str(e)) from e


def _first_title(blocks: list[dict], fallback: str) -> str:
    h = next((b["text"] for b in blocks if b["t"] == "h"), None)
    return (h or fallback.rsplit(".", 1)[0])[:200]


@router.get("/about")
async def about(db: DB, actor: CurrentActor) -> dict:
    rows = await db.scalars(select(AboutDoc).where(AboutDoc.archived_at.is_(None)).order_by(AboutDoc.position, AboutDoc.id))
    return {"docs": [_about_out(d) for d in rows], "can_edit": actor.is_staff and actor.can(*ABOUT_EDIT), "socials": await socials(db)}


async def socials(db: DB) -> list[dict]:
    """The school's pages in social networks (Настройки → «О школе»); only https links are given out."""
    from app.services.values import setting

    out = []
    for kind in ("telegram", "instagram", "tiktok"):
        url = str(await setting(db, f"social_{kind}") or "").strip()
        if url.startswith("https://") and len(url) <= 300:
            out.append({"kind": kind, "url": url})
    return out


@router.post("/about", status_code=201)
async def about_add(db: DB, actor: Actor = require(*ABOUT_EDIT), file: UploadFile = File(...),
                    title: str | None = Form(default=None, max_length=200)) -> dict:
    name, blocks = await _read_docx(file)
    last = await db.scalar(select(func.max(AboutDoc.position)).where(AboutDoc.archived_at.is_(None)))
    d = AboutDoc(title=(title or "").strip() or _first_title(blocks, name), file_name=name, position=(last or 0) + 1,
                 blocks=blocks, created_by=actor.id)
    db.add(d)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="about.add", entity="about_doc", entity_id=d.id, ip=actor.ip, note=name)
    await db.commit()
    await db.refresh(d)
    return _about_out(d)


@router.put("/about/{doc_id}/file")
async def about_replace(doc_id: int, db: DB, actor: Actor = require(*ABOUT_EDIT), file: UploadFile = File(...)) -> dict:
    d = await db.get(AboutDoc, doc_id)
    if d is None or d.archived_at is not None:
        raise not_found("Документ")
    d.file_name, d.blocks = await _read_docx(file)
    await write_audit(db, actor_id=actor.id, action="about.replace", entity="about_doc", entity_id=d.id, ip=actor.ip, note=d.file_name)
    await db.commit()
    await db.refresh(d)
    return _about_out(d)


class AboutIn(In):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    position: int | None = Field(default=None, ge=0, le=1000)


@router.patch("/about/{doc_id}")
async def about_edit(doc_id: int, body: AboutIn, db: DB, actor: Actor = require(*ABOUT_EDIT)) -> dict:
    d = await db.get(AboutDoc, doc_id)
    if d is None or d.archived_at is not None:
        raise not_found("Документ")
    if body.title is not None:
        d.title = body.title.strip()
    if body.position is not None:
        d.position = body.position
    await db.commit()
    await db.refresh(d)
    return _about_out(d)


@router.delete("/about/{doc_id}", status_code=204)
async def about_remove(doc_id: int, db: DB, actor: Actor = require(*ABOUT_EDIT)) -> None:
    d = await db.get(AboutDoc, doc_id)
    if d is None or d.archived_at is not None:
        raise not_found("Документ")
    d.archived_at = now()  # kept in the database, only hidden
    await write_audit(db, actor_id=actor.id, action="about.remove", entity="about_doc", entity_id=d.id, ip=actor.ip, note=d.title)
    await db.commit()


# ---------- «Новости и объявления» ----------
KINDS = ("news", "announcement")
AUDIENCES = ("all", "staff", "clients")


MAX_NEWS_FILES = 10
IMAGE_EXT = (".jpg", ".png", ".webp", ".gif")
FILE_LINK_TTL = 6 * 3600  # the page may stay open for hours


class NewsFile(In):
    key: str = Field(min_length=8, max_length=64)  # what POST /files answered
    name: str = Field(min_length=1, max_length=255)


def _keep_files(items: list[NewsFile]) -> list[dict]:
    """The files as they are stored with the post: each must be an uploaded file, the same file is kept once."""
    import os

    out, seen = [], set()
    for f in items:
        path = files.path_of(f.key)
        if path is None:
            raise bad_request("Файл не найден, загрузите его ещё раз")
        if f.key not in seen:
            seen.add(f.key)
            out.append({"key": f.key, "name": f.name.strip()[:255] or "файл", "size": os.path.getsize(path)})
    return out


def _files_out(n: NewsPost) -> list[dict]:
    return [{"key": f["key"], "name": f["name"], "size": f.get("size") or 0,
             "kind": "image" if f["key"].lower().endswith(IMAGE_EXT) else "file",
             "url": files.signed_url(f["key"], ttl=FILE_LINK_TTL, name=f["name"])}
            for f in (n.files or []) if files.path_of(f["key"])]


class NewsIn(In):
    files: list[NewsFile] = Field(default_factory=list, max_length=MAX_NEWS_FILES)
    kind: str = Field(default="news", pattern="^(news|announcement)$")
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    audience: str = Field(default="all", pattern="^(all|staff|clients)$")
    branch_id: int | None = Field(default=None, ge=1)


async def _my_news_scope(db: DB, actor: CurrentActor) -> tuple[tuple[str, ...], set[int] | None]:
    """(audiences shown to me, my branches; None = every branch)."""
    if actor.is_staff:
        every = actor.is_owner or (actor.can(*NEWS_EDIT) and actor.scope(*NEWS_EDIT) == NETWORK)
        return ("all", "staff"), None if every else set(actor.branch_ids)
    return ("all", "clients"), {s.branch_id for s in await my_students(db, actor)}


def _news_out(n: NewsPost, author: str | None, branch: str | None, mine: bool) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "audience": n.audience, "branch_id": n.branch_id,
            "branch": branch, "published_at": n.published_at, "author": author, "can_edit": mine, "files": _files_out(n)}


@router.get("/news")
async def news(db: DB, actor: CurrentActor, kind: str | None = Query(default=None, pattern="^(news|announcement)$"),
               limit: int = Query(50, ge=1, le=200), before_id: int | None = Query(default=None, ge=1)) -> dict:
    audiences, branches = await _my_news_scope(db, actor)
    q = (select(NewsPost, User.full_name, Branch.name).outerjoin(User, User.id == NewsPost.author_id)
         .outerjoin(Branch, Branch.id == NewsPost.branch_id)
         .where(NewsPost.archived_at.is_(None), NewsPost.audience.in_(audiences)))
    if branches is not None:
        q = q.where(NewsPost.branch_id.is_(None) | NewsPost.branch_id.in_(branches))
    if kind:
        q = q.where(NewsPost.kind == kind)
    if before_id:
        q = q.where(NewsPost.id < before_id)
    editor = actor.is_staff and actor.can(*NEWS_EDIT)
    net = editor and actor.scope(*NEWS_EDIT) == NETWORK
    rows = (await db.execute(q.order_by(NewsPost.id.desc()).limit(limit))).all()
    return {"items": [_news_out(n, a if actor.is_staff else None, b, bool(editor and (net or n.branch_id in actor.branch_ids)))
                      for n, a, b in rows],
            "can_create": bool(editor)}


async def _recipients(db: DB, n: NewsPost) -> list[tuple[int, str]]:
    """(user id, kind) of everyone the post is for: active accounts only."""
    out: dict[int, str] = {}
    live = (User.archived_at.is_(None), User.is_active.is_(True))
    if n.audience in ("all", "staff"):
        q = select(User.id).where(User.kind == UserKind.STAFF, *live)
        if n.branch_id:
            # the staff of the branch and those who work in every branch (owner: no branch rows needed)
            in_branch = select(UserBranch.user_id).where(UserBranch.branch_id == n.branch_id)
            nobody = ~select(UserBranch.user_id).where(UserBranch.user_id == User.id).exists()
            q = q.where(User.id.in_(in_branch) | nobody)
        out.update({i: UserKind.STAFF for i in await db.scalars(q)})
    if n.audience in ("all", "clients"):
        st = (Student.archived_at.is_(None), *([Student.branch_id == n.branch_id] if n.branch_id else []))
        own = select(User.id).join(Student, Student.user_id == User.id).where(*live, *st)
        par = (select(User.id).join(StudentGuardian, StudentGuardian.user_id == User.id)
               .join(Student, Student.id == StudentGuardian.student_id).where(*live, *st))
        for q in (own, par):
            out.update({i: "client" for i in await db.scalars(q) if i not in out})
    return list(out.items())


def _may_post(actor: Actor, branch_id: int | None) -> None:
    if actor.scope(*NEWS_EDIT) == NETWORK or actor.is_owner:
        return
    if branch_id is None or branch_id not in actor.branch_ids:
        raise forbidden("Выберите свой филиал: новость для всех филиалов создаёт администратор сети")


@router.post("/news", status_code=201)
async def news_add(body: NewsIn, db: DB, actor: Actor = require(*NEWS_EDIT)) -> dict:
    _may_post(actor, body.branch_id)
    if body.branch_id and await db.get(Branch, body.branch_id) is None:
        raise not_found("Филиал")
    n = NewsPost(kind=body.kind, title=body.title.strip(), body=body.body.strip(), audience=body.audience,
                 branch_id=body.branch_id, published_at=now(), author_id=actor.id, files=_keep_files(body.files))
    db.add(n)
    await db.flush()
    head = "Объявление" if n.kind == "announcement" else "Новость"
    people = await _recipients(db, n)
    for uid, kind in people:
        if uid == actor.id:
            continue
        await notify_user(db, uid, "news", f"{head}: {n.title}", n.body,
                          link=f"/news?id={n.id}" if kind == UserKind.STAFF else f"/portal/news?id={n.id}",
                          meta_={"news_id": n.id})
    await write_audit(db, actor_id=actor.id, action="news.add", entity="news_post", entity_id=n.id, branch_id=n.branch_id,
                      ip=actor.ip, note=n.title)
    await db.commit()
    await db.refresh(n)
    return {**_news_out(n, actor.user.full_name, None, True), "notified": len(people) - (1 if any(u == actor.id for u, _ in people) else 0)}


async def _post(db: DB, actor: Actor, news_id: int) -> NewsPost:
    n = await db.get(NewsPost, news_id)
    if n is None or n.archived_at is not None:
        raise not_found("Запись")
    _may_post(actor, n.branch_id)
    return n


class NewsEdit(In):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=8000)
    kind: str | None = Field(default=None, pattern="^(news|announcement)$")
    files: list[NewsFile] | None = Field(default=None, max_length=MAX_NEWS_FILES)  # the whole list as it should be


@router.patch("/news/{news_id}")
async def news_edit(news_id: int, body: NewsEdit, db: DB, actor: Actor = require(*NEWS_EDIT)) -> dict:
    """The text is corrected in place; nobody is told again."""
    n = await _post(db, actor, news_id)
    for k, v in body.model_dump(exclude_unset=True, exclude={"files"}).items():
        if v is not None:
            setattr(n, k, v.strip())
    if body.files is not None:
        n.files = _keep_files(body.files)
    await write_audit(db, actor_id=actor.id, action="news.edit", entity="news_post", entity_id=n.id, branch_id=n.branch_id, ip=actor.ip)
    await db.commit()
    await db.refresh(n)
    return _news_out(n, None, None, True)


@router.delete("/news/{news_id}", status_code=204)
async def news_remove(news_id: int, db: DB, actor: Actor = require(*NEWS_EDIT)) -> None:
    n = await _post(db, actor, news_id)
    n.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="news.remove", entity="news_post", entity_id=n.id, branch_id=n.branch_id,
                      ip=actor.ip, note=n.title)
    await db.commit()


# ---------- «Моя карта»: the student's way through the courses ----------
DEFAULT_WEEK = 3  # lessons a week when the group has no timetable yet
DEFAULT_MONTH = 12  # lessons a month


async def _path(db: DB, level: Level) -> list[Level]:
    """The courses in the order they are studied: the chain «следующий уровень» around the student's course; where the
    chain is not set in «Справочники», the courses of the same track by their order."""
    levels = list(await db.scalars(select(Level).where(Level.archived_at.is_(None)).order_by(Level.order, Level.id)))
    by_id = {x.id: x for x in levels}
    prev = {x.next_level_id: x for x in levels if x.next_level_id}
    chain, seen = [level], {level.id}
    while (p := prev.get(chain[0].id)) is not None and p.id not in seen:
        chain.insert(0, p)
        seen.add(p.id)
    while (n := by_id.get(chain[-1].next_level_id or 0)) is not None and n.id not in seen:
        chain.append(n)
        seen.add(n.id)
    if len(chain) > 1:
        return chain
    same = [x for x in levels if x.track == level.track and x.is_kids == level.is_kids]
    return same if level in same else [level]


async def learning_map(db: DB, s: Student) -> dict:
    level = await db.get(Level, s.level_id) if s.level_id else None
    if level is None:
        return {"levels": [], "current_level_id": None, "finish_on": None, "per_week": DEFAULT_WEEK, "percent": 0}
    path = await _path(db, level)
    plan = dict((await db.execute(select(PlanItem.level_id, func.count()).where(
        PlanItem.archived_at.is_(None), PlanItem.level_id.in_([x.id for x in path])).group_by(PlanItem.level_id))).all())
    size = {x.id: plan.get(x.id) or max(x.duration_months, 1) * DEFAULT_MONTH for x in path}

    # the student's group of this course: how far it is by the plan and how often it meets
    g = (await db.execute(
        select(Group).join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.student_id == s.id, GroupMember.left_on.is_(None), Group.archived_at.is_(None), Group.kind != "club")
        .order_by((Group.level_id == level.id).desc(), GroupMember.id.desc()).limit(1))).scalar()
    per_week, done, group_name = DEFAULT_WEEK, 0, None
    if g is not None:
        group_name = g.name
        days = [len(r.weekdays or []) for r in await db.scalars(select(ScheduleRule).where(
            ScheduleRule.group_id == g.id, ScheduleRule.archived_at.is_(None), ScheduleRule.valid_from <= today(),
            ScheduleRule.valid_to.is_(None) | (ScheduleRule.valid_to >= today())))]
        per_week = min(max(sum(days), 1), 7) if days else DEFAULT_WEEK
        if g.level_id == level.id and plan.get(level.id):
            last = await db.scalar(select(Lesson.plan_item_id).where(
                Lesson.group_id == g.id, Lesson.plan_item_id.is_not(None), Lesson.status != LessonStatus.CANCELLED)
                .order_by(Lesson.starts_at.desc()).limit(1))
            if last:
                item = await db.get(PlanItem, last)
                if item is not None and item.level_id == level.id:
                    done = await db.scalar(select(func.count()).select_from(PlanItem).where(
                        PlanItem.level_id == level.id, PlanItem.archived_at.is_(None), PlanItem.position <= item.position)) or 0
    if not done:  # no plan picked yet: the lessons of this course the student came to
        done = await db.scalar(
            select(func.count()).select_from(Attendance).join(Lesson, Lesson.id == Attendance.lesson_id)
            .where(Attendance.student_id == s.id, Lesson.level_id == level.id, Lesson.is_support.is_(False),
                   Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE)))) or 0
    done = min(done, size[level.id])

    # Owner, 15.12.2026: next to «Пройден» the day the course was finished: his last lesson of that level, else the
    # day of his Final Test of it (old results typed in). A course before the student came to us has no date.
    ended: dict[int, date] = {}
    before = [x.id for x in path if x.id != level.id]
    if before:
        from app.models import OldTestScore
        from app.services.clock import local

        for lid, at in (await db.execute(
                select(Lesson.level_id, func.max(Lesson.starts_at)).join(Attendance, Attendance.lesson_id == Lesson.id)
                .where(Attendance.student_id == s.id, Lesson.level_id.in_(before), Lesson.is_support.is_(False),
                       Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE))).group_by(Lesson.level_id))).all():
            ended[lid] = local(at).date()
        for lid, d in (await db.execute(select(OldTestScore.level_id, func.max(OldTestScore.taken_on)).where(
                OldTestScore.student_id == s.id, OldTestScore.kind == "final", OldTestScore.level_id.in_(before))
                .group_by(OldTestScore.level_id))).all():
            ended[lid] = max(ended.get(lid, d), d)

    # Owner, 18.12.2026: the student's own certificate (date + QR) right on the road, at the level it was given for
    from app.models import Certificate
    from app.services.certificates import qr_svg, verify_url

    certs = {c.level_id: c for c in await db.scalars(select(Certificate).where(
        Certificate.student_id == s.id, Certificate.revoked_at.is_(None)))}

    def cert(lid: int) -> dict | None:
        c = certs.get(lid)
        if c is None:
            return None
        d = c.data or {}
        return {"id": c.id, "test_date": d.get("test_date"), "issue_date": d.get("issue_date"), "level_code": d.get("level_code"),
                "score": d.get("score"), "max_score": d.get("max_score"), "verify_url": verify_url(c.token), "qr": qr_svg(verify_url(c.token))}

    out, at, state = [], today(), "done"
    total = sum(size.values())
    passed = 0
    for x in path:
        row = {"id": x.id, "name": x.name, "color": x.color, "months": x.duration_months, "lessons": size[x.id],
               "lessons_done": size[x.id], "finish_on": None}
        if x.id == level.id:
            state = "current"
            left = size[x.id] - done
            at = at + timedelta(days=math.ceil(left / per_week * 7))
            row.update(state="current", lessons_done=done, finish_on=at, group=group_name, certificate=cert(x.id))
            passed += done
            out.append(row)
            state = "next"
            continue
        if state == "done":
            passed += size[x.id]
            row.update(state="done", ended_on=ended.get(x.id))
        else:
            at = at + timedelta(days=math.ceil(size[x.id] / per_week * 7))
            row.update(state="next", lessons_done=0, finish_on=at)
        row["certificate"] = cert(x.id)
        out.append(row)
    return {"levels": out, "current_level_id": level.id, "finish_on": at, "per_week": per_week,
            "percent": round(passed / total * 100) if total else 0}


@router.get("/portal/students/{student_id}/map")
async def my_map(student_id: int, db: DB, actor: CurrentActor) -> dict:
    return await learning_map(db, await portal_student(db, actor, student_id, allow_blocked=True))


@router.get("/students/{student_id}/map")
async def student_map(student_id: int, db: DB, actor: Actor = require("students", "view")) -> dict:
    return await learning_map(db, await get_student_scoped(db, actor, student_id, "students", "view"))


# ---------- Speaking Club (открытые уроки) of the student's branch ----------
async def clubs(db: DB, branch_id: int, start: date, days: int) -> list[dict]:
    a, b = at_local(start, time(0)), at_local(start + timedelta(days=days), time(0))
    rows = (await db.execute(
        select(Lesson, Group.name, Room.name, User.full_name).join(Group, Group.id == Lesson.group_id)
        .join(Room, Room.id == Lesson.room_id).join(User, User.id == func.coalesce(Lesson.actual_teacher_id, Lesson.teacher_id))
        .where(Group.kind == "club", Group.archived_at.is_(None), Lesson.branch_id == branch_id,
               Lesson.starts_at >= a, Lesson.starts_at < b, Lesson.status != LessonStatus.CANCELLED)
        .order_by(Lesson.starts_at))).all()
    return [{"id": x.id, "starts_at": x.starts_at, "ends_at": x.ends_at, "group": g, "room": r, "teacher": t,
             "status": x.status, "topic": x.topic, "club": True} for x, g, r, t in rows]


@router.get("/portal/students/{student_id}/clubs")
async def my_clubs(student_id: int, db: DB, actor: CurrentActor, start: date | None = None,
                   days: int = Query(14, ge=1, le=62)) -> list[dict]:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    return await clubs(db, s.branch_id, start or today(), days)
