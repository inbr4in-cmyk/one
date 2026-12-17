"""«Справка об обучении» (owner's ТЗ, 15–17.12.2026).

Staff (docs.issue: the director everywhere, the office manager in his branch): check what the справка would say, fill
the missing fields (they are saved to the card), issue it with a number, print it, upload the signed scan («Готова»),
void a wrong one (docs.void), the journal. The student or parent in the cabinet: ask for one; with complete data it
gets a number at once («Ждёт подписи»), else it waits for the manager without a number («Проверяет менеджер»); the
office manager gets a task to print and sign it; the cabinet can download only the signed scan."""
import os
import secrets
from datetime import date, timedelta

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import or_, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.permissions import NETWORK
from app.core.schemas import In
from app.models import Role, Student, StudentGuardian, StudyReference, User
from app.models.identity import UserBranch, UserKind, UserRole
from app.modules.portal.access import portal_student
from app.modules.students.scope import get_student_scoped
from app.services import retention
from app.services import study_reference as svc
from app.services.clock import at_local, now, today
from app.services.messaging import notify_user

router = APIRouter(tags=["references"])
OPEN = ("review", "sign")
SCAN_MAX = 10 * 1024 * 1024
SCAN_TYPES = {b"%PDF": ("application/pdf", ".pdf"), b"\x89PNG": ("image/png", ".png"), b"\xff\xd8\xff": ("image/jpeg", ".jpg")}
TASK_KIND = "study_ref"


def _out(r: StudyReference, names: dict[int, str] | None = None, student: str | None = None) -> dict:
    return {"id": r.id, "number": r.number, "status": r.status, "purpose": r.purpose, "student_id": r.student_id,
            "student": student, "branch_id": r.branch_id, "issued_at": r.issued_at, "created_at": r.created_at,
            "created_kind": r.created_kind, "created_by": (names or {}).get(r.created_by), "ready_at": r.ready_at,
            "has_scan": bool(r.scan_path), "void_reason": r.void_reason, "review_note": r.review_note}


async def _office(db, branch_id: int) -> list[int]:
    """Who prints and signs: the branch's office managers; without one, its branch admins (or the owner)."""
    ids = list(await db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
                                .join(UserBranch, UserBranch.user_id == User.id)
                                .where(Role.code == "office_manager", Role.archived_at.is_(None), UserBranch.branch_id == branch_id,
                                       User.is_active.is_(True), User.archived_at.is_(None)).distinct()))
    return ids or await retention.branch_admins(db, branch_id)


async def _open(db, student_id: int) -> StudyReference | None:
    return await db.scalar(select(StudyReference).where(StudyReference.student_id == student_id, StudyReference.status.in_(OPEN))
                           .order_by(StudyReference.id.desc()))


async def _staff_ref(db, actor: Actor, ref_id: int, action: str = "issue") -> StudyReference:
    r = await db.get(StudyReference, ref_id)
    if r is None:
        raise not_found("Справка")
    allowed = actor.branches_for("docs", action)
    if allowed is not None and r.branch_id not in allowed:
        raise not_found("Справка")
    return r


async def _student(db, actor: Actor, student_id: int) -> Student:
    s = await get_student_scoped(db, actor, student_id)
    actor.ensure_branch("docs", "issue", s.branch_id)
    return s


# ---------- staff ----------
@router.get("/students/{student_id}/reference/check")
async def check(student_id: int, db: DB, actor: Actor = require("docs", "issue"), group_ids: str | None = None,
                level_id: int | None = None, with_birth: bool = True, with_schedule: bool = True, purpose: str | None = None) -> dict:
    s = await _student(db, actor, student_id)
    ids = [int(x) for x in (group_ids or "").split(",") if x.strip().isdigit()] or None
    out = await svc.gather(db, s, group_ids=ids, level_id=level_id, with_birth=with_birth, with_schedule=with_schedule,
                           purpose=purpose or svc.DEFAULT_PURPOSE)
    o = await _open(db, s.id)
    out["open"] = _out(o) if o else None
    out["card"] = {"birth_date": s.birth_date, "gender": s.gender, "study_start": s.study_start, "source": s.source}
    return out


class IssueIn(In):
    purpose: str = Field(default=svc.DEFAULT_PURPOSE, min_length=2, max_length=255)
    with_birth: bool = True
    with_schedule: bool = True
    group_ids: list[int] | None = Field(default=None, max_length=10)
    level_id: int | None = None
    # missing fields filled here are saved to the student's card
    birth_date: date | None = None
    gender: str | None = Field(default=None, pattern="^(m|f)$")
    study_start: date | None = None


@router.post("/students/{student_id}/references", status_code=201)
async def issue(student_id: int, body: IssueIn, db: DB, actor: Actor = require("docs", "issue")) -> dict:
    s = await _student(db, actor, student_id)
    await db.execute(select(Student.id).where(Student.id == s.id).with_for_update())
    changed = {}
    if body.birth_date and body.birth_date != s.birth_date:
        if not date(1930, 1, 1) <= body.birth_date <= today():
            raise bad_request("Неверная дата рождения")
        changed["birth_date"] = (s.birth_date, body.birth_date)
        s.birth_date = body.birth_date
    if body.gender and body.gender != s.gender:
        changed["gender"] = (s.gender, body.gender)
        s.gender = body.gender
    if body.study_start:
        if not date(2015, 1, 1) <= body.study_start <= today():
            raise bad_request("Неверная дата начала обучения")
        changed["study_start"] = (s.study_start, body.study_start)
        s.study_start, s.study_start_ok = body.study_start, True
    if changed:
        await write_audit(db, actor_id=actor.id, action="student.update", entity="student", entity_id=s.id, branch_id=s.branch_id,
                          ip=actor.ip, before={k: str(v[0]) for k, v in changed.items()}, after={k: str(v[1]) for k, v in changed.items()},
                          note="справка об обучении")
    await db.flush()
    g = await svc.gather(db, s, group_ids=body.group_ids, level_id=body.level_id, with_birth=body.with_birth,
                         with_schedule=body.with_schedule, purpose=body.purpose)
    if g["blocks"]:
        raise bad_request(g["blocks"][0])
    if g["missing"]:
        raise bad_request("Не хватает данных: " + ", ".join({"birth_date": "дата рождения", "gender": "пол", "study_start": "дата начала обучения",
                                                               "level": "уровень"}[m] for m in g["missing"]))
    r = await _open(db, s.id)
    if r is not None and r.status == "sign":
        raise conflict(f"Справка {r.number} ещё не готова: сначала загрузите скан или аннулируйте её")
    if r is None:
        r = StudyReference(student_id=s.id, branch_id=s.branch_id, created_by=actor.id, created_kind="staff")
        db.add(r)
    r.status, r.purpose, r.data, r.issued_by = "sign", g["data"]["purpose"], g["data"], actor.id
    await svc.assign_number(db, r)
    await db.flush()
    if r.created_kind != "staff":  # asked in the cabinet: the office manager prints it and gets it signed
        await retention.close_tasks(db, s.id, TASK_KIND)
        t = await retention.follow_up(db, s, TASK_KIND, f"Справка {r.number}: распечатать, подписать у директора, поставить печать",
                                      f"{s.full_name}. Для предъявления {r.purpose}. Скан подписанной справки загрузите в журнал справок.",
                                      actor.id, hours=24, who=await _office(db, s.branch_id))
        r.task_id = t.id if t else r.task_id
    await write_audit(db, actor_id=actor.id, action="reference.issue", entity="student", entity_id=s.id, branch_id=s.branch_id,
                      ip=actor.ip, after={"reference": r.id, "number": r.number, "purpose": r.purpose})
    await db.commit()
    return _out(r)


@router.get("/students/{student_id}/references")
async def student_refs(student_id: int, db: DB, actor: Actor = require("docs", "issue")) -> dict:
    s = await _student(db, actor, student_id)
    rows = list(await db.scalars(select(StudyReference).where(StudyReference.student_id == s.id).order_by(StudyReference.id.desc())))
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.created_by for r in rows if r.created_by} or {0})))).all())
    return {"items": [_out(r, names) for r in rows], "can_void": actor.can("docs", "void")}


@router.get("/references")
async def journal(db: DB, actor: Actor = require("docs", "issue"), q: str | None = None, branch_id: int | None = None,
                  date_from: date | None = None, date_to: date | None = None, status: str | None = None) -> dict:
    query = select(StudyReference, Student.full_name).join(Student, Student.id == StudyReference.student_id)
    allowed = actor.branches_for("docs", "issue")
    if allowed is not None:
        query = query.where(StudyReference.branch_id.in_(allowed or {0}))
    if branch_id:
        query = query.where(StudyReference.branch_id == branch_id)
    if status in ("review", "sign", "ready", "void"):
        query = query.where(StudyReference.status == status)
    if date_from:
        query = query.where(StudyReference.created_at >= at_local(date_from))
    if date_to:
        query = query.where(StudyReference.created_at < at_local(date_to + timedelta(days=1)))
    if q and q.strip():
        like = f"%{q.strip()[:60]}%"
        query = query.where(or_(Student.full_name.ilike(like), StudyReference.number.ilike(like)))
    rows = (await db.execute(query.order_by(StudyReference.id.desc()).limit(300))).all()
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.created_by for r, _ in rows if r.created_by} or {0})))).all())
    return {"items": [_out(r, names, n) for r, n in rows], "legal": await svc.legal(db),
            "can_void": actor.can("docs", "void"), "can_legal": actor.scope("docs", "issue") == NETWORK}


class LegalIn(In):
    ip_name: str = Field(min_length=3, max_length=200)
    director: str = Field(min_length=3, max_length=200)


@router.put("/references/legal")
async def put_legal(body: LegalIn, db: DB, actor: Actor = require("docs", "issue")) -> dict:
    if actor.scope("docs", "issue") != NETWORK:
        raise forbidden("Название ИП и руководителя вводит директор")
    before = await svc.legal(db)
    out = await svc.save_legal(db, body.ip_name, body.director, actor.id)
    await write_audit(db, actor_id=actor.id, action="reference.legal", entity="setting", entity_id=None, ip=actor.ip, before=before, after=out)
    await db.commit()
    return out


@router.get("/references/{ref_id}/pdf")
async def ref_pdf(ref_id: int, db: DB, actor: Actor = require("docs", "issue")) -> Response:
    r = await _staff_ref(db, actor, ref_id)
    if not r.number:
        raise bad_request("Справка ещё без номера: проверьте данные и сформируйте её")
    await write_audit(db, actor_id=actor.id, action="reference.download", entity="student", entity_id=r.student_id,
                      branch_id=r.branch_id, ip=actor.ip, after={"reference": r.id})
    await db.commit()
    return Response(svc.render(r.data), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="spravka-{r.seq or r.id}.pdf"', "Cache-Control": "no-store"})


def _scan_dir() -> str:
    return os.path.join(get_settings().storage_dir, "references")


@router.post("/references/{ref_id}/scan")
async def upload_scan(ref_id: int, db: DB, file: UploadFile = File(...), actor: Actor = require("docs", "issue")) -> dict:
    r = await _staff_ref(db, actor, ref_id)
    if r.status != "sign":
        raise bad_request("Скан загружается к справке со статусом «Ждёт подписи»")
    data = await file.read(SCAN_MAX + 1)
    if len(data) > SCAN_MAX:
        raise bad_request("Файл больше 10 МБ")
    kind = next((v for k, v in SCAN_TYPES.items() if data.startswith(k)), None)
    if kind is None:
        raise bad_request("Нужен PDF, JPG или PNG")
    os.makedirs(_scan_dir(), mode=0o700, exist_ok=True)
    name = f"{r.id}-{secrets.token_hex(8)}{kind[1]}"
    with open(os.path.join(_scan_dir(), name), "wb") as f:
        f.write(data)
    r.scan_path, r.scan_name, r.status, r.ready_at = name, kind[0], "ready", now()
    await retention.close_tasks(db, r.student_id, TASK_KIND)
    s = await db.get(Student, r.student_id)
    who = {s.user_id} if s.user_id else set()
    who |= set(await db.scalars(select(StudentGuardian.user_id).where(StudentGuardian.student_id == s.id)))
    for uid in who:
        await notify_user(db, uid, "news", f"Справка об обучении готова: {r.number}",
                          body="Скачайте её в кабинете или заберите оригинал в филиале.", link="/portal/progress")
    await write_audit(db, actor_id=actor.id, action="reference.ready", entity="student", entity_id=r.student_id, branch_id=r.branch_id,
                      ip=actor.ip, after={"reference": r.id, "number": r.number})
    await db.commit()
    return _out(r)


def _scan(r: StudyReference) -> Response:
    path = os.path.join(_scan_dir(), os.path.basename(r.scan_path or ""))
    if not r.scan_path or not os.path.isfile(path):
        raise not_found("Скан")
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1]
    return Response(data, media_type=r.scan_name or "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="spravka-{r.year}-{(r.seq or 0):04d}{ext}"', "Cache-Control": "no-store"})


@router.get("/references/{ref_id}/scan")
async def staff_scan(ref_id: int, db: DB, actor: Actor = require("docs", "issue")) -> Response:
    return _scan(await _staff_ref(db, actor, ref_id))


class VoidIn(In):
    reason: str = Field(min_length=3, max_length=255)


@router.post("/references/{ref_id}/void")
async def void(ref_id: int, body: VoidIn, db: DB, actor: Actor = require("docs", "void")) -> dict:
    r = await _staff_ref(db, actor, ref_id, "void")
    if r.status == "void":
        return _out(r)
    r.status, r.void_reason, r.voided_at, r.voided_by = "void", body.reason.strip(), now(), actor.id
    await retention.close_tasks(db, r.student_id, TASK_KIND)
    await write_audit(db, actor_id=actor.id, action="reference.void", entity="student", entity_id=r.student_id, branch_id=r.branch_id,
                      ip=actor.ip, after={"reference": r.id, "number": r.number, "reason": r.void_reason})
    await db.commit()
    return _out(r)


# ---------- cabinet ----------
def _portal_out(r: StudyReference) -> dict:
    return {"id": r.id, "number": r.number, "status": r.status, "purpose": r.purpose, "created_at": r.created_at,
            "ready": r.status == "ready" and bool(r.scan_path)}


@router.get("/portal/students/{student_id}/reference")
async def portal_preview(student_id: int, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    g = await svc.gather(db, s)
    d = g["data"]
    rows = list(await db.scalars(select(StudyReference).where(StudyReference.student_id == s.id, StudyReference.status != "void")
                                 .order_by(StudyReference.id.desc()).limit(20)))
    can = s.status == "active" and s.archived_at is None and not any(r.status in OPEN for r in rows)
    return {"preview": {k: d[k] for k in ("full_name", "branch", "level", "groups", "schedule", "start")},
            "can_request": can, "blocked": [b for b in g["blocks"] if "ИП" not in b], "items": [_portal_out(r) for r in rows]}


class AskIn(In):
    purpose: str = Field(default=svc.DEFAULT_PURPOSE, min_length=2, max_length=255)


@router.post("/portal/students/{student_id}/references", status_code=201)
async def portal_ask(student_id: int, body: AskIn, db: DB, actor: CurrentActor) -> dict:
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    await db.execute(select(Student.id).where(Student.id == s.id).with_for_update())
    if await _open(db, s.id):
        raise conflict("Справка уже заказана: дождитесь, пока она будет готова")
    g = await svc.gather(db, s, purpose=body.purpose)
    if s.status != "active" or s.archived_at is not None:
        raise bad_request(g["blocks"][0] if g["blocks"] else "Ученик сейчас не учится")
    kind = "student" if actor.user.kind == UserKind.STUDENT else "parent"
    r = StudyReference(student_id=s.id, branch_id=s.branch_id, created_by=actor.id, created_kind=kind,
                       purpose=g["data"]["purpose"], data=g["data"])
    db.add(r)
    if g["blocks"] or g["missing"]:
        r.status = "review"
        r.review_note = "; ".join(g["blocks"] + [{"birth_date": "нет даты рождения", "gender": "не указан пол",
                                                   "study_start": "не подтверждена дата начала обучения",
                                                   "level": "нужно выбрать уровень"}[m] for m in g["missing"]])[:1000]
        await db.flush()
        t = await retention.follow_up(db, s, TASK_KIND, f"Справка об обучении: проверить данные ({s.full_name})",
                                      f"Заказана из кабинета. {r.review_note}. Исправьте карточку и сформируйте справку в карточке ученика.",
                                      actor.id, hours=24, who=await _office(db, s.branch_id))
    else:
        r.status = "sign"
        await svc.assign_number(db, r)
        await db.flush()
        t = await retention.follow_up(db, s, TASK_KIND, f"Справка {r.number}: распечатать, подписать у директора, поставить печать",
                                      f"{s.full_name}. Для предъявления {r.purpose}. Заказана из кабинета. Скан подписанной справки "
                                      "загрузите в журнал справок.", actor.id, hours=24, who=await _office(db, s.branch_id))
    r.task_id = t.id if t else None
    await write_audit(db, actor_id=actor.id, action="reference.request", entity="student", entity_id=s.id, branch_id=s.branch_id,
                      after={"reference": r.id, "status": r.status, "number": r.number})
    await db.commit()
    return _portal_out(r)


async def _portal_ref(db, actor, ref_id: int) -> StudyReference:
    r = await db.get(StudyReference, ref_id)
    if r is None:
        raise not_found("Справка")
    await portal_student(db, actor, r.student_id, allow_blocked=True)
    return r


@router.get("/portal/references/{ref_id}/scan")
async def portal_scan(ref_id: int, db: DB, actor: CurrentActor) -> Response:
    r = await _portal_ref(db, actor, ref_id)
    if r.status != "ready":
        raise forbidden("Справку можно скачать после подписи и печати")
    return _scan(r)


class ReportIn(In):
    text: str = Field(min_length=3, max_length=1000)


@router.post("/portal/references/{ref_id}/report")
async def portal_report(ref_id: int, body: ReportIn, db: DB, actor: CurrentActor) -> dict:
    """«Сообщить об ошибке»: a task for the manager of the branch."""
    r = await _portal_ref(db, actor, ref_id)
    s = await db.get(Student, r.student_id)
    t = await retention.follow_up(db, s, "study_ref_error", f"Ошибка в справке {r.number or ''}: {s.full_name}".replace("  ", " "),
                                  f"Сообщили из кабинета: {body.text.strip()}", actor.id, hours=24, who=await _office(db, s.branch_id))
    await db.commit()
    return {"ok": True, "task": bool(t)}

