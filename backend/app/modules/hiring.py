"""«Найм» (owner's ТЗ 24.12.2026), stage 1: vacancies, the hiring funnel, the candidate's card, interviews with score
sheets, refusal with a reason, the reserve, an offer approved by the owner, the trainee, «Принять» and the HR documents.

Rights (module «Найм»): view, edit, vacancies, decide, hire, docs, pii. An interviewer without «Найм» sees only the
candidates he interviews: the resume, the files and his own score sheet. Salary expectations and the hire-only data need
«pii». Every view of an HR document and every change of the hire-only data is in the audit log."""
import os
import re
import secrets
from datetime import date, datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require, require_staff
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.permissions import NETWORK
from app.core.schemas import In
from app.core.security import hash_password, validate_password_strength
from app.models import Role, User, UserBranch, UserRole
from app.models.hiring import Candidate, CandidateEvent, CandidateFile, HireStage, HrDocument, Interview, InterviewScore, Vacancy
from app.models.identity import UserKind
from app.models.org import Branch
from app.models.payroll import FacePerson
from app.models.work import StaffProfile
from app.services import contract as contract_svc
from app.services import contract_doc, files
from app.services import hiring as svc
from app.services.clock import local, now, today

router = APIRouter(tags=["hiring"])
SCAN_MAX = 10 * 1024 * 1024
SCAN_TYPES = {b"%PDF": ("application/pdf", ".pdf"), b"\x89PNG": ("image/png", ".png"), b"\xff\xd8\xff": ("image/jpeg", ".jpg")}
RESUME_TYPES = {"application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword",
                "image/jpeg", "image/png", "video/mp4"}
HIRE_KEYS = ("doc", "iin", "address", "iban")


# ---------- access ----------
def _branch_ok(actor: Actor, action: str, branch_id: int | None, extra: list[int] | None = None) -> bool:
    allowed = actor.branches_for("hiring", action)
    if allowed is None or branch_id is None and not extra:
        return True
    return branch_id in allowed or bool(set(extra or []) & allowed)


async def _interviewer_of(db: DB, actor: Actor, c: Candidate) -> bool:
    rows = await db.scalars(select(Interview.interviewer_ids).where(Interview.candidate_id == c.id))
    return any(actor.id in (ids or []) for ids in rows)


async def _candidate(db: DB, actor: Actor, cid: int, action: str = "view") -> tuple[Candidate, bool]:
    """→ (candidate, full access). Interviewers without «Найм» get a limited card of their own candidates only."""
    c = await db.get(Candidate, cid)
    if c is None:
        raise not_found("Кандидат")
    if actor.can("hiring", action) and _branch_ok(actor, action, c.branch_id):
        return c, True
    if action == "view" and await _interviewer_of(db, actor, c):
        return c, False
    raise forbidden()


async def _can_hire(db: DB, actor: Actor, what: str = "hire") -> bool:
    if actor.can("hiring", what):
        return True
    return "branch_admin" in actor.role_codes and actor.can("hiring", "decide") and bool((await svc.config(db)).get("hire_by_branch_admin"))


async def _need_hire(db: DB, actor: Actor, c: Candidate | None, what: str = "hire") -> None:
    if not await _can_hire(db, actor, what):
        raise forbidden()
    if c is not None and not actor.can("hiring", what) and c.branch_id not in actor.branch_ids:
        raise forbidden("Нет доступа к этому филиалу")


async def _names(db: DB, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}


# ---------- reference data ----------
@router.get("/hiring/meta")
async def meta(db: DB, actor: Actor = require_staff()) -> dict:
    full = actor.can("hiring", "view")
    cfg = await svc.config(db)
    stages = [] if not full else [
        {"id": s.id, "code": s.code, "name": s.name, "sort": s.sort, "hang_hours": s.hang_hours, "kind": s.kind, "teacher_only": s.teacher_only}
        for s in await db.scalars(select(HireStage).where(HireStage.archived_at.is_(None)).order_by(HireStage.sort))]
    roles = [{"id": r.id, "name": r.name, "code": r.code} for r in await db.scalars(
        select(Role).where(Role.archived_at.is_(None), Role.code.not_in(("student", "parent", "intern"))).order_by(Role.name))] if full else []
    return {
        "stages": stages, "sources": list(svc.SOURCES), "roles": roles, "forms": cfg["forms"],
        "reject_reasons": cfg["reject_reasons"], "hire_fields": cfg["hire_fields"], "doc_kinds": svc.DOC_KINDS,
        "rights": {"view": full, **{a: actor.can("hiring", a) for a in ("edit", "vacancies", "decide", "pii")},
                   "hire": await _can_hire(db, actor), "docs": await _can_hire(db, actor, "docs"), "owner": actor.is_owner},
    }


class SettingsIn(In):
    reject_reasons: list[str] | None = Field(default=None, max_length=40)
    forms: dict | None = None
    messages: dict[str, str] | None = None
    hire_fields: list[str] | None = Field(default=None, max_length=20)
    numbering: dict[str, str] | None = None
    retention_days: int | None = Field(default=None, ge=0, le=3650)
    hire_by_branch_admin: bool | None = None
    employer: dict[str, str] | None = None


@router.get("/hiring/settings")
async def get_settings_(db: DB, actor: Actor = require("hiring", "vacancies")) -> dict:
    cfg = await svc.config(db)
    if not actor.can("hiring", "docs"):  # the director's ID card is seen by who makes the documents
        cfg["employer"] = {k: ("•••" if val else "") for k, val in cfg["employer"].items()}
    return {**cfg, "templates": {k: await svc.template(db, k) for k in svc.DOC_KINDS}, "contracts": await svc.contracts(db),
            "fields": sorted(svc.DOC_FIELDS), "terms": svc.TERMS}


@router.put("/hiring/settings")
async def put_settings(body: SettingsIn, db: DB, actor: Actor = require("hiring", "vacancies")) -> dict:
    v = body.model_dump(exclude_none=True)
    if "hire_by_branch_admin" in v and not actor.is_owner:
        raise forbidden("Это решает супер-админ")
    if "employer" in v:
        if not actor.can("hiring", "docs"):
            raise forbidden("Реквизиты меняет тот, кто готовит документы")
        v["employer"] = {k: str(v["employer"].get(k) or "").strip()[:300] for k in svc.DEFAULT_CFG["employer"]}
    if "forms" in v:
        for code, f in v["forms"].items():
            crit = (f or {}).get("criteria") or []
            if not isinstance(f, dict) or not str(f.get("name") or "").strip() or not crit or len(crit) > 20:
                raise bad_request(f"Анкета «{code}»: нужно название и от 1 до 20 критериев")
            f["criteria"] = [{"name": str(x.get("name") or "")[:120], "weight": max(1, min(5, int(x.get("weight") or 1)))}
                             for x in crit if str(x.get("name") or "").strip()]
    if "reject_reasons" in v:
        v["reject_reasons"] = [r.strip()[:120] for r in v["reject_reasons"] if r.strip()] or svc.DEFAULT_CFG["reject_reasons"]
        if "Другое" not in v["reject_reasons"]:
            v["reject_reasons"].append("Другое")
    out = await svc.save_config(db, v, actor.id)
    await write_audit(db, actor_id=actor.id, action="hiring.settings", entity="setting", entity_id=None, ip=actor.ip, after={"keys": sorted(v)})
    await db.commit()
    return out


# ---------- vacancies ----------
class VacancyIn(In):
    title: str = Field(min_length=2, max_length=255)
    role_id: int | None = None
    branch_ids: list[int] = []
    headcount: int = Field(default=1, ge=1, le=50)
    need_by: date | None = None
    employment: str | None = Field(default=None, max_length=255)
    schedule: str | None = Field(default=None, max_length=255)
    pay_scheme: str = Field(default="rates", pattern="^(rates|salary|both)$")
    salary: int = Field(default=0, ge=0, le=100_000_000)
    salary_text: str | None = Field(default=None, max_length=255)
    requirements: str | None = Field(default=None, max_length=5000)
    duties: str | None = Field(default=None, max_length=5000)
    conditions: str | None = Field(default=None, max_length=5000)
    ad_ru: str | None = Field(default=None, max_length=5000)
    ad_kk: str | None = Field(default=None, max_length=5000)
    owner_id: int | None = None
    interviewer_ids: list[int] = []
    form_code: str | None = Field(default=None, max_length=64)
    course_ids: list[int] = []
    mentor_id: int | None = None
    intern_days: int = Field(default=5, ge=0, le=90)
    hh_publish: bool = False
    hh_url: str | None = Field(default=None, max_length=255)
    status: str = Field(default="draft", pattern="^(draft|open|paused|closed)$")


async def _vacancy_out(db: DB, v: Vacancy, counts: dict | None = None) -> dict:
    names = await _names(db, [v.owner_id, v.mentor_id, *(v.interviewer_ids or [])])
    role = await db.get(Role, v.role_id) if v.role_id else None
    days = ((v.closed_at or now()) - v.opened_at).days if v.opened_at else None
    return {
        **{k: getattr(v, k) for k in VacancyIn.model_fields}, "id": v.id, "role": role.name if role else None,
        "role_code": role.code if role else None, "owner": names.get(v.owner_id), "mentor": names.get(v.mentor_id),
        "interviewers": [{"id": i, "name": names.get(i)} for i in v.interviewer_ids or []], "days_open": days,
        "counts": counts or {}, "created_at": v.created_at,
    }


async def _check_vacancy(db: DB, actor: Actor, body: VacancyIn) -> None:
    allowed = actor.branches_for("hiring", "vacancies")
    if allowed is not None and (not body.branch_ids or not set(body.branch_ids) <= allowed):
        raise forbidden("Вакансия только своего филиала")
    if body.role_id and not await db.get(Role, body.role_id):
        raise bad_request("Роль не найдена")


@router.get("/hiring/vacancies")
async def vacancies(db: DB, actor: Actor = require("hiring", "view"), status: str | None = None) -> list[dict]:
    q = select(Vacancy).where(Vacancy.archived_at.is_(None)).order_by(Vacancy.id.desc())
    if status:
        q = q.where(Vacancy.status == status)
    rows = [v for v in await db.scalars(q) if _branch_ok(actor, "view", None, v.branch_ids) or not v.branch_ids]
    counts: dict[int, dict] = {}
    for vid, sid, n in await db.execute(select(Candidate.vacancy_id, Candidate.stage_id, func.count()).where(
            Candidate.archived_at.is_(None), Candidate.vacancy_id.in_([v.id for v in rows])).group_by(Candidate.vacancy_id, Candidate.stage_id)):
        counts.setdefault(vid, {})[str(sid)] = n
    return [await _vacancy_out(db, v, counts.get(v.id)) for v in rows]


@router.post("/hiring/vacancies", status_code=201)
async def create_vacancy(body: VacancyIn, db: DB, actor: Actor = require("hiring", "vacancies")) -> dict:
    await _check_vacancy(db, actor, body)
    v = Vacancy(**body.model_dump(), created_by=actor.id)
    if v.owner_id is None:
        from app.services.retention import methodists
        v.owner_id = (await methodists(db, (body.branch_ids or [None])[0]))[:1][0] if await methodists(db, None) else actor.id
    if v.status == "open":
        v.opened_at = now()
    db.add(v)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="hiring.vacancy", entity="hire_vacancy", entity_id=v.id, ip=actor.ip,
                      after={"title": v.title, "status": v.status})
    await db.commit()
    return await _vacancy_out(db, v)


@router.put("/hiring/vacancies/{vacancy_id}")
async def update_vacancy(vacancy_id: int, body: VacancyIn, db: DB, actor: Actor = require("hiring", "vacancies")) -> dict:
    v = await db.get(Vacancy, vacancy_id)
    if v is None or v.archived_at:
        raise not_found("Вакансия")
    await _check_vacancy(db, actor, body)
    if not _branch_ok(actor, "vacancies", None, v.branch_ids) and v.branch_ids:
        raise forbidden()
    before = v.status
    for k, val in body.model_dump().items():
        setattr(v, k, val)
    if v.status == "open" and not v.opened_at:
        v.opened_at = now()
    if v.status == "closed" and before != "closed":
        v.closed_at = now()
    if v.status != "closed":
        v.closed_at = None
    await write_audit(db, actor_id=actor.id, action="hiring.vacancy", entity="hire_vacancy", entity_id=v.id, ip=actor.ip,
                      before={"status": before}, after={"title": v.title, "status": v.status})
    await db.commit()
    return await _vacancy_out(db, v)


@router.get("/hiring/vacancies/{vacancy_id}/reserve")
async def reserve_for(vacancy_id: int, db: DB, actor: Actor = require("hiring", "view")) -> list[dict]:
    """Candidates in «Кадровый резерв» for the vacancy's role (ТЗ 8: suggested when a vacancy opens)."""
    v = await db.get(Vacancy, vacancy_id)
    if v is None:
        raise not_found("Вакансия")
    st = await svc.stage(db, "reserve")
    q = select(Candidate).where(Candidate.stage_id == st.id, Candidate.archived_at.is_(None))
    if v.role_id:
        q = q.where(or_(Candidate.reserve_role_id == v.role_id, Candidate.reserve_role_id.is_(None)))
    return [{"id": c.id, "full_name": c.full_name, "score": c.score, "lost_reason": c.lost_reason} for c in await db.scalars(q.limit(50))]


# ---------- candidates ----------
class Edu(In):
    place: str = Field(default="", max_length=255)
    what: str = Field(default="", max_length=255)
    years: str = Field(default="", max_length=64)


class Exp(In):
    place: str = Field(default="", max_length=255)
    role: str = Field(default="", max_length=255)
    period: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=1000)


class CandidateIn(In):
    full_name: str = Field(min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    birth_date: date | None = None
    district: str | None = Field(default=None, max_length=255)
    languages: list[str] = Field(default=[], max_length=10)
    english_claimed: str | None = Field(default=None, max_length=255)
    english_test: str | None = Field(default=None, max_length=255)
    education: list[Edu] = Field(default=[], max_length=20)
    experience: list[Exp] = Field(default=[], max_length=30)
    certificates: str | None = Field(default=None, max_length=5000)
    salary_expect: str | None = Field(default=None, max_length=255)
    schedule_pref: str | None = Field(default=None, max_length=255)
    ready_from: date | None = None
    consent: bool = False
    consent_source: str | None = Field(default=None, max_length=255)
    vacancy_id: int | None = None
    branch_id: int | None = None
    source: str = Field(default="other", max_length=16)
    referrer_id: int | None = None
    owner_id: int | None = None
    tags: list[str] = Field(default=[], max_length=20)
    force: bool = False  # save although the phone or e-mail is already known


class CandidatePatch(CandidateIn):
    full_name: str | None = Field(default=None, max_length=255)  # type: ignore[assignment]
    consent: bool | None = None  # type: ignore[assignment]
    source: str | None = Field(default=None, max_length=16)  # type: ignore[assignment]


def _short(c: Candidate, stages: dict[int, HireStage], names: dict[int, str], vac: dict[int, str], pii: bool) -> dict:
    s = stages.get(c.stage_id)
    hang = bool(s and s.hang_hours and s.kind == "work" and svc.add_work_hours(c.stage_changed_at, s.hang_hours) <= now())
    return {"id": c.id, "full_name": c.full_name, "phone": c.phone, "stage_id": c.stage_id, "vacancy_id": c.vacancy_id,
            "vacancy": vac.get(c.vacancy_id), "branch_id": c.branch_id, "source": c.source, "owner": names.get(c.owner_id),
            "owner_id": c.owner_id, "score": c.score, "tags": c.tags or [], "stage_changed_at": c.stage_changed_at,
            "hanging": hang, "salary_expect": c.salary_expect if pii else None, "created_at": c.created_at,
            "employment_status": c.employment_status, "lost_reason": c.lost_reason}


@router.get("/hiring/candidates")
async def candidates(db: DB, actor: Actor = require_staff(), vacancy_id: int | None = None, branch_id: int | None = None,
                     stage_id: int | None = None, source: str | None = None, owner_id: int | None = None,
                     q: str | None = Query(None, max_length=100), archived: bool = False) -> list[dict]:
    stmt = select(Candidate).where(Candidate.archived_at.is_not(None) if archived else Candidate.archived_at.is_(None))
    if actor.can("hiring", "view"):
        allowed = actor.branches_for("hiring", "view")
        if allowed is not None:
            stmt = stmt.where(or_(Candidate.branch_id.in_(allowed), Candidate.branch_id.is_(None)))
    else:
        mine = [cid for cid, ids in (await db.execute(select(Interview.candidate_id, Interview.interviewer_ids))).all() if actor.id in (ids or [])]
        stmt = stmt.where(Candidate.id.in_(mine or [0]))
    for col, val in ((Candidate.vacancy_id, vacancy_id), (Candidate.branch_id, branch_id), (Candidate.stage_id, stage_id),
                     (Candidate.source, source), (Candidate.owner_id, owner_id)):
        if val is not None:
            stmt = stmt.where(col == val)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Candidate.full_name.ilike(like), Candidate.phone.ilike(like), Candidate.email.ilike(like)))
    rows = list(await db.scalars(stmt.order_by(Candidate.stage_changed_at.desc()).limit(500)))
    stages = {s.id: s for s in await db.scalars(select(HireStage))}
    vac = dict((await db.execute(select(Vacancy.id, Vacancy.title))).all())
    names = await _names(db, [c.owner_id for c in rows])
    full = actor.can("hiring", "view")
    return [{**_short(c, stages, names, vac, actor.can("hiring", "pii")), **({} if full else {"phone": None})} for c in rows]


@router.post("/hiring/candidates/check")
async def check_duplicates(body: dict, db: DB, actor: Actor = require("hiring", "edit")) -> list[dict]:
    return await svc.duplicates(db, svc.phone_or_none(str(body.get("phone") or "")), str(body.get("email") or "")[:255])


@router.post("/hiring/candidates", status_code=201)
async def create_candidate(body: CandidateIn, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    if body.source not in svc.SOURCES:
        raise bad_request("Неизвестный источник")
    if body.branch_id is not None:
        actor.ensure_branch("hiring", "edit", body.branch_id)
    v = await db.get(Vacancy, body.vacancy_id) if body.vacancy_id else None
    if body.vacancy_id and v is None:
        raise bad_request("Вакансия не найдена")
    phone = svc.phone_or_none(body.phone)
    dup = await svc.duplicates(db, phone, body.email)
    if dup and not body.force:
        raise conflict("Такой телефон или e-mail уже есть: " + "; ".join(
            f"{ {'candidate': 'кандидат', 'staff': 'сотрудник', 'student': 'ученик'}[d['kind']]} {d['name']}" for d in dup[:3]))
    st = await svc.stage(db, "new")
    data = body.model_dump(exclude={"force", "consent", "phone", "education", "experience"})
    if not actor.can("hiring", "pii"):
        data.pop("salary_expect", None)
    c = Candidate(**data, phone=phone, education=[e.model_dump() for e in body.education], experience=[e.model_dump() for e in body.experience],
                  stage_id=st.id, stage_changed_at=now(), consent_at=now() if body.consent else None)
    if c.branch_id is None and v and len(v.branch_ids or []) == 1:
        c.branch_id = v.branch_ids[0]
    if c.owner_id is None and v:
        c.owner_id = v.owner_id
    db.add(c)
    await db.flush()
    await svc.event(db, c, "created", f"Источник: {c.source}" + (f"; дубль: {dup[0]['name']}" if dup else ""), actor.id)
    await svc.on_new(db, c, actor.id)
    await db.commit()
    return await card(c.id, db, actor)


@router.get("/hiring/candidates/{cid}")
async def card(cid: int, db: DB, actor: Actor = require_staff()) -> dict:
    c, full = await _candidate(db, actor, cid)
    pii = full and actor.can("hiring", "pii")
    stages = {s.id: s for s in await db.scalars(select(HireStage))}
    v = await db.get(Vacancy, c.vacancy_id) if c.vacancy_id else None
    ivs = list(await db.scalars(select(Interview).where(Interview.candidate_id == c.id).order_by(Interview.starts_at)))
    scores = list(await db.scalars(select(InterviewScore).where(InterviewScore.candidate_id == c.id)))
    events = list(await db.scalars(select(CandidateEvent).where(CandidateEvent.candidate_id == c.id).order_by(CandidateEvent.id.desc()).limit(200))) if full else []
    fl = list(await db.scalars(select(CandidateFile).where(CandidateFile.candidate_id == c.id).order_by(CandidateFile.id)))
    names = await _names(db, [c.owner_id, c.referrer_id, c.mentor_id, c.user_id, *[s.user_id for s in scores], *[e.actor_id for e in events],
                              *[u for i in ivs for u in i.interviewer_ids or []]])
    cfg = await svc.config(db)
    out = _short(c, stages, names, {v.id: v.title} if v else {}, pii)
    out.update({
        "full": full, "email": c.email if full else None, "phone": c.phone if full else None, "birth_date": c.birth_date if full else None,
        "district": c.district if full else None, "languages": c.languages or [], "english_claimed": c.english_claimed,
        "english_test": c.english_test, "education": c.education or [], "experience": c.experience or [], "certificates": c.certificates,
        "schedule_pref": c.schedule_pref, "ready_from": c.ready_from, "consent_at": c.consent_at, "consent_source": c.consent_source,
        "referrer": names.get(c.referrer_id), "referrer_id": c.referrer_id, "lost_note": c.lost_note if full else None,
        "reserve_role_id": c.reserve_role_id, "offer": c.offer if full else None, "user_id": c.user_id, "mentor_id": c.mentor_id,
        "mentor": names.get(c.mentor_id), "intern_from": c.intern_from, "intern_until": c.intern_until, "intern_result": c.intern_result,
        "hired_at": c.hired_at, "teacher_vacancy": await svc.is_teacher_vacancy(db, c),
        "vacancy_role_id": v.role_id if v else None, "vacancy_branch_ids": v.branch_ids if v else [],
        "hire_data": {k: bool(val) for k, val in (c.hire_data or {}).items()} if pii else None,
        "files": [{"id": f.id, "name": f.name, "kind": f.kind, "url": files.signed_url(f.file_key, name=f.name), "created_at": f.created_at} for f in fl],
        "interviews": [{
            "id": i.id, "kind": i.kind, "starts_at": i.starts_at, "minutes": i.minutes, "branch_id": i.branch_id, "room_id": i.room_id,
            "online_url": i.online_url, "status": i.status, "interviewers": [{"id": u, "name": names.get(u)} for u in i.interviewer_ids or []],
            "form_code": await svc.default_form(db, c, i.kind),
            "scores": [{"user_id": s.user_id, "user": names.get(s.user_id), "total": s.total, "verdict": s.verdict, "comment": s.comment,
                        "answers": s.answers, "mine": s.user_id == actor.id}
                       for s in scores if s.interview_id == i.id and (full or s.user_id == actor.id)],
        } for i in ivs if full or actor.id in (i.interviewer_ids or [])],
        "events": [{"id": e.id, "at": e.at, "kind": e.kind, "text": e.text, "actor": names.get(e.actor_id)} for e in events],
        "duplicates": await svc.duplicates(db, c.phone, c.email, exclude=c.id) if full else [],
        "docs": [{"id": d.id, "kind": d.kind, "number": d.number, "status": d.status}
                 for d in await db.scalars(select(HrDocument).where(HrDocument.candidate_id == c.id).order_by(HrDocument.id))] if full else [],
        "forms": cfg["forms"],
    })
    return out


@router.patch("/hiring/candidates/{cid}")
async def update_candidate(cid: int, body: CandidatePatch, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    data = body.model_dump(exclude_unset=True, exclude={"force"})
    if "salary_expect" in data and not actor.can("hiring", "pii"):
        raise forbidden("Ожидания по зарплате видит и меняет сотрудник с правом «Личные данные»")
    if "source" in data and data["source"] not in svc.SOURCES:
        raise bad_request("Неизвестный источник")
    if "branch_id" in data and data["branch_id"] is not None:
        actor.ensure_branch("hiring", "edit", data["branch_id"])
    if "vacancy_id" in data and data["vacancy_id"] != c.vacancy_id:
        nv = await db.get(Vacancy, data["vacancy_id"]) if data["vacancy_id"] else None
        old = await db.get(Vacancy, c.vacancy_id) if c.vacancy_id else None
        await svc.event(db, c, "vacancy", f"Вакансия: {old.title if old else '—'} → {nv.title if nv else '—'}", actor.id)
    if "phone" in data:
        data["phone"] = svc.phone_or_none(data["phone"])
    if "consent" in data:
        c.consent_at = (c.consent_at or now()) if data.pop("consent") else None
    for key in ("education", "experience"):
        if key in data:
            data[key] = [dict(x) for x in data[key] or []]
    changed = [k for k, val in data.items() if getattr(c, k) != val]
    for k, val in data.items():
        if k == "full_name" and not val:
            continue
        setattr(c, k, val)
    if changed:
        await svc.event(db, c, "edit", "Изменено: " + ", ".join(changed), actor.id)
    await db.commit()
    return await card(c.id, db, actor)


class StageIn(In):
    stage_id: int


@router.post("/hiring/candidates/{cid}/stage")
async def move(cid: int, body: StageIn, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    s = await db.get(HireStage, body.stage_id)
    if s is None:
        raise not_found("Этап")
    if s.kind != "work" or s.code == "intern":
        raise bad_request("На этот этап ведут кнопки «Отказ», «В резерв», «Стажировка» и «Принять»")
    if s.teacher_only and not await svc.is_teacher_vacancy(db, c):
        raise bad_request("Пробный урок только для вакансий учителя")
    if c.hired_at:
        raise bad_request("Кандидат уже принят")
    await _set_stage(db, c, s, actor.id)
    await db.commit()
    return await card(c.id, db, actor)


async def _set_stage(db: DB, c: Candidate, s: HireStage, actor_id: int | None, note: str | None = None) -> None:
    old = await db.get(HireStage, c.stage_id)
    if old and old.id == s.id:
        return
    c.stage_id, c.stage_changed_at, c.hang_noted_at = s.id, now(), None
    await svc.event(db, c, "stage", f"{old.name if old else '—'} → {s.name}" + (f". {note}" if note else ""), actor_id)
    await svc.close_tasks(db, c, "review", *[f"hang:{x}" for x, *_ in svc.STAGES])
    if c.hh_negotiation_id and s.code in ("interview_set", "rejected"):  # the applicant sees it on hh.kz (owner 27.12.2026)
        from app.services import hh
        err = await hh.answer(db, c, "invite" if s.code == "interview_set" else "discard")
        if err:
            await svc.event(db, c, "comment", f"hh.kz: не удалось отправить ответ ({err})", None)


class CommentIn(In):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/hiring/candidates/{cid}/comment")
async def comment(cid: int, body: CommentIn, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    await svc.event(db, c, "comment", body.text.strip(), actor.id)
    await db.commit()
    return await card(c.id, db, actor)


@router.post("/hiring/candidates/{cid}/files")
async def upload_file(cid: int, db: DB, file: UploadFile = File(...), kind: str = Form("resume"),
                      actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    data = await file.read(files.max_bytes() + 1)
    ctype = (file.content_type or "").split(";")[0].strip()
    if ctype not in RESUME_TYPES:
        raise bad_request("Можно PDF, DOCX, JPG, PNG или MP4")
    if err := files.check(ctype, data):
        raise bad_request(err)
    key = files.save(data, ctype)
    name = (file.filename or "файл")[:200]
    db.add(CandidateFile(candidate_id=c.id, file_key=key, name=name, kind=kind if kind in ("resume", "certificate", "video", "other") else "other",
                         created_by=actor.id))
    await svc.event(db, c, "file", f"Файл: {name}", actor.id)
    await db.commit()
    return await card(c.id, db, actor)


@router.delete("/hiring/candidates/{cid}/files/{fid}")
async def delete_file(cid: int, fid: int, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    f = await db.get(CandidateFile, fid)
    if f is None or f.candidate_id != c.id:
        raise not_found("Файл")
    await svc.event(db, c, "file", f"Убран файл: {f.name}", actor.id)
    await db.delete(f)
    await db.commit()
    return await card(c.id, db, actor)


@router.post("/hiring/candidates/{cid}/archive")
async def archive(cid: int, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    c.archived_at = None if c.archived_at else now()
    await svc.event(db, c, "edit", "В архиве" if c.archived_at else "Из архива", actor.id)
    await db.commit()
    return {"ok": True, "archived": c.archived_at is not None}


# ---------- interviews ----------
class InterviewIn(In):
    kind: str = Field(default="interview", pattern="^(interview|demo)$")
    starts_at: datetime
    minutes: int = Field(default=45, ge=10, le=480)
    branch_id: int | None = None
    room_id: int | None = None
    online_url: str | None = Field(default=None, max_length=255)
    interviewer_ids: list[int] = Field(min_length=1, max_length=10)
    force: bool = False


@router.post("/hiring/candidates/{cid}/interviews")
async def add_interview(cid: int, body: InterviewIn, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    if body.kind == "demo" and not await svc.is_teacher_vacancy(db, c):
        raise bad_request("Пробный урок только для вакансий учителя")
    if body.online_url and not body.online_url.startswith("https://"):
        raise bad_request("Ссылка должна начинаться с https://")
    if not body.force and (b := await svc.busy(db, body.interviewer_ids, body.starts_at, body.minutes)):
        raise conflict("В это время заняты: " + ", ".join(b))
    i = Interview(**body.model_dump(exclude={"force"}), candidate_id=c.id, created_by=actor.id)
    db.add(i)
    await db.flush()
    await _set_stage(db, c, await svc.stage(db, "demo" if body.kind == "demo" else "interview_set"), actor.id)
    await svc.event(db, c, "interview", f"{'Пробный урок' if body.kind == 'demo' else 'Собеседование'} {svc.fmt_when(i.starts_at)}", actor.id)
    for uid in body.interviewer_ids:
        await svc.task(db, c, f"interview:{i.id}:{uid}", "Провести собеседование" if body.kind == "interview" else "Посмотреть пробный урок",
                       [uid], due=i.starts_at + timedelta(minutes=i.minutes), creator=actor.id)
    await db.commit()
    return await card(c.id, db, actor)


class InterviewPatch(In):
    status: str | None = Field(default=None, pattern="^(planned|done|cancelled)$")
    starts_at: datetime | None = None
    minutes: int | None = Field(default=None, ge=10, le=480)
    interviewer_ids: list[int] | None = Field(default=None, min_length=1, max_length=10)
    online_url: str | None = Field(default=None, max_length=255)
    room_id: int | None = None


@router.patch("/hiring/interviews/{iid}")
async def update_interview(iid: int, body: InterviewPatch, db: DB, actor: Actor = require("hiring", "edit")) -> dict:
    i = await db.get(Interview, iid)
    if i is None:
        raise not_found("Собеседование")
    c, _ = await _candidate(db, actor, i.candidate_id, "edit")
    data = body.model_dump(exclude_unset=True)
    if "starts_at" in data and data["starts_at"] != i.starts_at:
        i.reminded, i.asked_form = False, False
    for k, val in data.items():
        setattr(i, k, val)
    if body.status == "done" and i.kind == "interview":
        await _set_stage(db, c, await svc.stage(db, "interview_done"), actor.id)
    if body.status == "cancelled":
        await svc.close_tasks(db, c, *[f"interview:{i.id}:{u}" for u in i.interviewer_ids or []], f"form:{i.id}")
    await svc.event(db, c, "interview", {"done": "Собеседование проведено", "cancelled": "Собеседование отменено"}.get(body.status or "", "Собеседование изменено"), actor.id)
    await db.commit()
    return await card(c.id, db, actor)


class Answer(In):
    name: str = Field(max_length=120)
    weight: float = Field(default=1, ge=0, le=5)
    score: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class ScoreIn(In):
    form_code: str | None = Field(default=None, max_length=64)
    answers: list[Answer] = Field(max_length=20)
    verdict: str = Field(pattern="^(yes|no|maybe)$")
    comment: str | None = Field(default=None, max_length=4000)


@router.put("/hiring/interviews/{iid}/score")
async def score(iid: int, body: ScoreIn, db: DB, actor: Actor = require_staff()) -> dict:
    """Each interviewer fills his own sheet (ТЗ 7.3)."""
    i = await db.get(Interview, iid)
    if i is None:
        raise not_found("Собеседование")
    if actor.id not in (i.interviewer_ids or []):
        raise forbidden("Анкету заполняет тот, кто проводил собеседование")
    c = await db.get(Candidate, i.candidate_id)
    s = await db.scalar(select(InterviewScore).where(InterviewScore.interview_id == i.id, InterviewScore.user_id == actor.id))
    if s is None:
        s = InterviewScore(interview_id=i.id, candidate_id=c.id, user_id=actor.id)
        db.add(s)
    answers = [a.model_dump() for a in body.answers]
    s.form_code, s.answers, s.total, s.verdict, s.comment = body.form_code, answers, svc.total(answers), body.verdict, body.comment
    if i.status == "planned" and i.starts_at <= now():
        i.status = "done"
        if i.kind == "interview":
            await _set_stage(db, c, await svc.stage(db, "interview_done"), actor.id)
    await db.flush()
    await svc.refresh_score(db, c)
    await svc.close_tasks(db, c, f"interview:{i.id}:{actor.id}", f"form:{i.id}")
    await svc.event(db, c, "score", f"Анкета: {s.total} из 5, {dict(yes='брать', no='не брать', maybe='сомневаюсь')[s.verdict]}", actor.id)
    await db.commit()
    return await card(c.id, db, actor)


# ---------- texts for the candidate (the staff send them; the school never writes first by itself) ----------
@router.get("/hiring/candidates/{cid}/message")
async def message(cid: int, db: DB, kind: str = Query(pattern="^(invite|reject|offer)$"), lang: str = Query("ru", pattern="^(ru|kk)$"),
                  actor: Actor = require("hiring", "edit")) -> dict:
    c, _ = await _candidate(db, actor, cid, "edit")
    cfg = await svc.config(db)
    i = await db.scalar(select(Interview).where(Interview.candidate_id == c.id, Interview.status == "planned").order_by(Interview.starts_at.desc()))
    b = await db.get(Branch, (i.branch_id if i else None) or c.branch_id) if ((i and i.branch_id) or c.branch_id) else None
    offer = c.offer or {}
    place = (i.online_url if i and i.online_url else ", ".join(x for x in (b.name if b else "", (b.address or "") if b else "", (b.gis_url or "") if b else "") if x))
    text = svc.render_text(cfg["messages"].get(f"{kind}_{lang}") or "", {
        "name": c.full_name.split(" ")[1] if len(c.full_name.split(" ")) > 1 else c.full_name, "when": svc.fmt_when(i.starts_at) if i else "",
        "place": place, "position": offer.get("position") or "", "branch": b.name if b else "",
        "start": svc.dmy(date.fromisoformat(offer["start"])) if offer.get("start") else ""})
    digits = "".join(ch for ch in c.phone or "" if ch.isdigit())
    return {"text": text, "wa": f"https://wa.me/{digits}?text={quote(text)}" if digits else None}


# ---------- decision: refusal, reserve, offer ----------
class RejectIn(In):
    reason: str = Field(min_length=2, max_length=120)
    note: str | None = Field(default=None, max_length=2000)
    reserve: bool = False
    reserve_role_id: int | None = None


@router.post("/hiring/candidates/{cid}/reject")
async def reject(cid: int, body: RejectIn, db: DB, actor: Actor = require("hiring", "decide")) -> dict:
    c, _ = await _candidate(db, actor, cid, "decide")
    if c.hired_at:
        raise bad_request("Кандидат уже принят")
    cfg = await svc.config(db)
    if body.reason not in cfg["reject_reasons"]:
        raise bad_request("Выберите причину из списка")
    if body.reason == "Другое" and not (body.note or "").strip():
        raise bad_request("Для «Другое» нужен комментарий")
    c.lost_reason, c.lost_note = body.reason, body.note
    c.reserve_role_id = body.reserve_role_id if body.reserve else None
    st = await svc.stage(db, "reserve" if body.reserve else "rejected")
    await _set_stage(db, c, st, actor.id, f"Причина: {body.reason}" + (f" ({body.note})" if body.note else ""))
    await svc.close_tasks(db, c)
    if c.offer:
        c.offer = {**c.offer, "status": "cancelled"}
    await _end_internship(db, c)
    await db.commit()
    return await card(c.id, db, actor)


class OfferIn(In):
    role_id: int
    branch_id: int
    position: str = Field(min_length=2, max_length=255)
    pay_scheme: str = Field(pattern="^(rates|salary|both)$")
    salary: int = Field(default=0, ge=0, le=100_000_000)
    start: date
    intern_days: int = Field(default=0, ge=0, le=90)
    probation: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=2000)


@router.post("/hiring/candidates/{cid}/offer")
async def offer(cid: int, body: OfferIn, db: DB, actor: Actor = require("hiring", "decide")) -> dict:
    """The offer goes to the owner first (ТЗ 8.1): a task «Согласовать оффер»; the owner's own offer is approved at once."""
    c, _ = await _candidate(db, actor, cid, "decide")
    actor.ensure_branch("hiring", "decide", body.branch_id)
    role = await db.get(Role, body.role_id)
    if role is None or role.code in ("owner", "student", "parent", "intern"):
        raise bad_request("Эту роль нельзя предложить")
    data = {**body.model_dump(mode="json"), "role": role.name, "by": actor.id, "at": now().isoformat()}
    if actor.is_owner:
        c.offer = {**data, "status": "approved", "approved_by": actor.id}
        await svc.event(db, c, "offer", f"Оффер согласован: {body.position}, выход {svc.dmy(body.start)}", actor.id)
    else:
        c.offer = {**data, "status": "asked"}
        pay = {"rates": "ставки", "salary": f"оклад {body.salary}", "both": f"оклад {body.salary} и ставки"}[body.pay_scheme]
        await svc.task(db, c, "offer", "Согласовать оффер", await svc.owners(db), svc.add_work_hours(now(), 24), creator=actor.id,
                       body=f"{body.position} ({role.name}), выход {svc.dmy(body.start)}, {pay}" + (f". {body.note}" if body.note else ""))
        await svc.event(db, c, "offer", f"Оффер на согласовании: {body.position}", actor.id)
    await _set_stage(db, c, await svc.stage(db, "decision"), actor.id)
    await db.commit()
    return await card(c.id, db, actor)


class ApproveIn(In):
    approve: bool
    note: str | None = Field(default=None, max_length=2000)


@router.post("/hiring/candidates/{cid}/offer/approve")
async def approve_offer(cid: int, body: ApproveIn, db: DB, actor: Actor = require("hiring", "view")) -> dict:
    if not actor.is_owner:
        raise forbidden("Оффер согласует супер-админ")
    c, _ = await _candidate(db, actor, cid)
    if not c.offer or c.offer.get("status") != "asked":
        raise bad_request("Нет оффера на согласовании")
    c.offer = {**c.offer, "status": "approved" if body.approve else "declined", "approved_by": actor.id, "owner_note": body.note}
    await svc.close_tasks(db, c, "offer")
    await svc.event(db, c, "offer", ("Оффер согласован" if body.approve else "Оффер не согласован") + (f": {body.note}" if body.note else ""), actor.id)
    if by := c.offer.get("by"):
        from app.services.messaging import notify_user
        await notify_user(db, by, "task", f"{'Согласован' if body.approve else 'Не согласован'} оффер: {c.full_name}", link=f"/interviews?c={c.id}")
    await db.commit()
    return await card(c.id, db, actor)


@router.post("/hiring/candidates/{cid}/offer/sent")
async def offer_sent(cid: int, db: DB, actor: Actor = require("hiring", "decide")) -> dict:
    c, _ = await _candidate(db, actor, cid, "decide")
    if not c.offer or c.offer.get("status") not in ("approved", "sent"):
        raise bad_request("Оффер ещё не согласован")
    c.offer = {**c.offer, "status": "sent", "sent_at": now().isoformat()}
    await svc.event(db, c, "offer", "Оффер отправлен кандидату", actor.id)
    await db.commit()
    return await card(c.id, db, actor)


# ---------- the trainee ----------
class InternIn(In):
    mentor_id: int
    days: int = Field(default=5, ge=1, le=90)
    start: date | None = None
    password: str | None = Field(default=None, max_length=255)


async def _intern_role(db: DB) -> Role:
    r = await db.scalar(select(Role).where(Role.code == "intern"))
    if r is None:
        raise bad_request("Нет роли «Стажёр»")
    return r


async def _end_internship(db: DB, c: Candidate) -> None:
    """A trainee who is refused loses the account at once (his sessions end)."""
    if not c.user_id or c.hired_at:
        return
    u = await db.get(User, c.user_id)
    if u is None or u.intern_role is None:
        return
    from app.modules.auth.service import revoke_all
    u.is_active = False
    await revoke_all(db, u.id, "intern_end")


@router.post("/hiring/candidates/{cid}/intern")
async def start_internship(cid: int, body: InternIn, db: DB, actor: Actor = require("hiring", "decide")) -> dict:
    """ТЗ 9: an account «Стажёр» with the phone as the login; sees only his training, his tasks and the staff chat.
    The internship is not paid."""
    c, _ = await _candidate(db, actor, cid, "decide")
    if not await _can_hire(db, actor) and not actor.can("hiring", "decide"):
        raise forbidden()
    if not c.phone:
        raise bad_request("Нужен телефон кандидата: это логин стажёра")
    if not c.offer or c.offer.get("status") not in ("approved", "sent"):
        raise bad_request("Сначала оффер, согласованный супер-админом")
    if body.password and (err := validate_password_strength(body.password)):
        raise bad_request(err)
    mentor = await db.get(User, body.mentor_id)
    if mentor is None or mentor.kind != UserKind.STAFF or not mentor.is_active:
        raise bad_request("Наставник не найден")
    role = await db.get(Role, c.offer["role_id"])
    u = await db.get(User, c.user_id) if c.user_id else await db.scalar(select(User).where(User.phone == c.phone))
    if u is not None and u.kind != UserKind.STAFF:
        raise conflict("Этот телефон занят учеником или родителем")
    if u is not None and u.intern_role is None and any(ur.role.code != "intern" for ur in u.roles):
        raise conflict("Этот телефон уже у сотрудника: стажировка не нужна, нажмите «Принять»")
    intern = await _intern_role(db)
    if u is None:
        u = User(kind=UserKind.STAFF, full_name=c.full_name, phone=c.phone, email=c.email, birth_date=c.birth_date,
                 position=f"Стажёр: {c.offer.get('position')}", salary=0, pay_scheme="rates",
                 password_hash=hash_password(body.password) if body.password else None, intern_role=role.code if role else None)
        db.add(u)
        await db.flush()
        db.add(UserRole(user_id=u.id, role_id=intern.id))
        db.add(UserBranch(user_id=u.id, branch_id=c.offer["branch_id"]))
    else:
        u.is_active, u.intern_role = True, role.code if role else None
        if body.password:
            u.password_hash = hash_password(body.password)
    c.user_id, c.mentor_id = u.id, mentor.id
    c.intern_from = body.start or today()
    c.intern_until = c.intern_from + timedelta(days=body.days - 1)
    await _set_stage(db, c, await svc.stage(db, "intern"), actor.id, f"Наставник: {mentor.full_name}, до {svc.dmy(c.intern_until)}")
    await svc.task(db, c, "intern_start", "Стажировка: встретить и вести стажёра", [mentor.id],
                   svc.add_work_hours(now(), 24), creator=actor.id, body=f"С {svc.dmy(c.intern_from)} по {svc.dmy(c.intern_until)}")
    await db.flush()
    await svc.task(db, c, "intern_learn", "Пройти обучение по своей должности", [u.id], due=datetime.combine(c.intern_until, datetime.min.time()).astimezone(),
                   creator=actor.id, body="Раздел «Обучение» и регламенты должности.")
    await write_audit(db, actor_id=actor.id, action="hiring.intern", entity="user", entity_id=u.id, ip=actor.ip,
                      after={"candidate": c.id, "role": role.code if role else None, "mentor": mentor.id})
    await db.commit()
    return await card(c.id, db, actor)


class InternResultIn(In):
    text: str = Field(min_length=2, max_length=4000)


@router.post("/hiring/candidates/{cid}/intern-result")
async def intern_result(cid: int, body: InternResultIn, db: DB, actor: Actor = require_staff()) -> dict:
    c = await db.get(Candidate, cid)
    if c is None:
        raise not_found("Кандидат")
    if actor.id != c.mentor_id and not (actor.can("hiring", "edit") and _branch_ok(actor, "edit", c.branch_id)):
        raise forbidden()
    c.intern_result = body.text
    await svc.close_tasks(db, c, "intern_end", "intern_start")
    await svc.event(db, c, "intern", f"Итог стажировки: {body.text}", actor.id)
    await svc.task(db, c, "decide_after_intern", "Решение после стажировки", await svc.lead_of(db, c), svc.add_work_hours(now(), 24), creator=actor.id)
    await db.commit()
    return {"ok": True}


@router.get("/hiring/intern/progress/{cid}")
async def intern_progress(cid: int, db: DB, actor: Actor = require("hiring", "view")) -> dict:
    """The trainee's training progress for the card: courses of his future role, materials done."""
    from app.models.assessment import Course, Material, MaterialProgress
    c, _ = await _candidate(db, actor, cid)
    u = await db.get(User, c.user_id) if c.user_id else None
    if u is None:
        return {"courses": []}
    out = []
    for crs in await db.scalars(select(Course).where(Course.archived_at.is_(None))):
        if crs.role_codes and u.intern_role not in crs.role_codes:
            continue
        total = await db.scalar(select(func.count()).select_from(Material).where(Material.course_id == crs.id, Material.archived_at.is_(None)))
        done = await db.scalar(select(func.count()).select_from(MaterialProgress).join(Material, Material.id == MaterialProgress.material_id)
                               .where(Material.course_id == crs.id, Material.archived_at.is_(None), MaterialProgress.user_id == u.id))
        out.append({"id": crs.id, "title": crs.title, "total": total or 0, "done": done or 0})
    return {"courses": out}


# ---------- «Принять» ----------
class HireIn(In):
    role_ids: list[int] = Field(min_length=1, max_length=5)
    branch_ids: list[int] = Field(min_length=1, max_length=5)
    position: str = Field(min_length=2, max_length=255)
    start: date
    pay_scheme: str = Field(pattern="^(rates|salary|both)$")
    salary: int = Field(default=0, ge=0, le=100_000_000)
    face_person_id: int | None = None
    hire_data: dict[str, str] = {}
    password: str | None = Field(default=None, max_length=255)
    probation: str | None = Field(default=None, max_length=255)
    probation_months: int | None = Field(default=None, ge=0, le=6)
    contract: str | None = Field(default=None, max_length=40)
    terms: dict[str, str] = {}


TERM_KEYS = {*svc.TERMS, "work_mode", "term_until"}


def _terms(raw: dict[str, str]) -> dict[str, str]:
    out = {}
    for k, val in raw.items():
        val = str(val or "").strip()[:300]
        if k not in TERM_KEYS or not val:
            continue
        kind = "date" if k == "term_until" else svc.TERMS.get(k, "text")
        if k == "work_mode" and val not in ("full", "part"):
            raise bad_request("Режим: full или part")
        if kind == "date":
            try:
                date.fromisoformat(val)
            except ValueError:
                raise bad_request(f"Дата: {k}") from None
        if kind == "number" and not val.replace(" ", "").isdigit():
            raise bad_request(f"Число: {k}")
        out[k] = val.replace(" ", "") if kind == "number" else val
    return out


async def _contract_code(db: DB, code: str | None, position: str, c: Candidate) -> str | None:
    items = await svc.contracts(db)
    if code:
        if not any(t["code"] == code for t in items):
            raise bad_request("Нет такого бланка договора")
        return code
    vac = await db.get(Vacancy, c.vacancy_id) if c.vacancy_id else None
    return svc.pick_contract(items, position) or svc.pick_contract(items, vac.title if vac else None)


@router.get("/hiring/contracts")
async def contract_list(db: DB, actor: Actor = require("hiring", "view"), cid: int | None = None, position: str | None = None) -> dict:
    """The contract blanks for «Принять»: the one fitting the position first, and what each asks."""
    items = await svc.contracts(db)
    c = await db.get(Candidate, cid) if cid else None
    pick = await _contract_code(db, None, position or "", c) if c else svc.pick_contract(items, position)
    return {"items": [{"code": t["code"], "title": t.get("title"), "terms": [f for f in t.get("fields") or [] if f in svc.TERMS]}
                      for t in items], "pick": pick, "default": bool(await svc.template(db, "labour_contract"))}


@router.get("/hiring/face-people")
async def face_people(db: DB, branch_id: int, actor: Actor = require("hiring", "view")) -> list[dict]:
    rows = await db.scalars(select(FacePerson).where(FacePerson.branch_id == branch_id, FacePerson.user_id.is_(None)).order_by(FacePerson.name))
    return [{"id": p.id, "name": p.name, "device_id": p.device_id} for p in rows]


@router.post("/hiring/candidates/{cid}/hire")
async def hire(cid: int, body: HireIn, db: DB, actor: Actor = require_staff()) -> dict:
    """ТЗ 10: the employee is created (or the trainee's account becomes the employee's, never a second one), the
    education, experience and files go to his profile, Face ID is linked, the order and the contract are prepared, and
    the admin, the office manager and the owner get their tasks. «Оформляется» until the signed order is uploaded."""
    from app.modules.admin.router import _check_assignable
    from app.modules.auth.service import revoke_all

    c = await db.get(Candidate, cid)
    if c is None:
        raise not_found("Кандидат")
    await _need_hire(db, actor, c)
    if c.hired_at:
        raise bad_request("Кандидат уже принят")
    if not c.phone:
        raise bad_request("Нужен телефон: это логин сотрудника")
    if not c.offer or c.offer.get("status") not in ("approved", "sent"):
        raise bad_request("Сначала оффер, согласованный супер-админом")
    roles = await _check_assignable(db, actor, body.role_ids, body.branch_ids)
    if any(r.code in ("intern", "student", "parent") for r in roles):
        raise bad_request("Эту роль нельзя дать сотруднику")
    if body.salary and not actor.can("payroll", "adjust") and not actor.is_owner:
        raise forbidden("Оклад ставит сотрудник с правом на зарплату")
    if body.password and (err := validate_password_strength(body.password)):
        raise bad_request(err)
    u = await db.get(User, c.user_id) if c.user_id else None
    other = await db.scalar(select(User).where(User.phone == c.phone))
    if other is not None and (u is None or other.id != u.id):
        if other.kind != UserKind.STAFF:
            raise conflict("Этот телефон занят учеником или родителем")
        if other.archived_at is None and other.is_active and other.intern_role is None:
            raise conflict(f"Телефон уже у сотрудника {other.full_name}")
        u = other  # an archived former employee or a trainee: the same account comes back
    fp = None
    if body.face_person_id:
        fp = await db.get(FacePerson, body.face_person_id)
        if fp is None or fp.user_id or fp.branch_id not in body.branch_ids:
            raise bad_request("Этого человека Face ID нельзя привязать")
    new = u is None
    if new:
        u = User(kind=UserKind.STAFF, full_name=c.full_name, phone=c.phone, email=c.email)
        db.add(u)
    u.position, u.salary, u.pay_scheme, u.birth_date = body.position, body.salary, body.pay_scheme, u.birth_date or c.birth_date
    u.email = u.email or c.email
    u.is_active, u.archived_at, u.intern_role = True, None, None
    if body.password:
        u.password_hash = hash_password(body.password)
    await db.flush()
    if not new:
        for ur in list(await db.scalars(select(UserRole).where(UserRole.user_id == u.id))):
            await db.delete(ur)
        for ub in list(await db.scalars(select(UserBranch).where(UserBranch.user_id == u.id))):
            await db.delete(ub)
        await db.flush()
        await revoke_all(db, u.id, "hired")  # the trainee's sessions end: he signs in again with the employee's rights
    for r in roles:
        db.add(UserRole(user_id=u.id, role_id=r.id))
    for b in set(body.branch_ids):
        db.add(UserBranch(user_id=u.id, branch_id=b))
    prof = await db.scalar(select(StaffProfile).where(StaffProfile.user_id == u.id))
    if prof is None:
        prof = StaffProfile(user_id=u.id, education=[], experience=[], awards=[])
        db.add(prof)
    if not prof.education:
        prof.education = [{"place": e.get("place"), "what": e.get("what"), "years": e.get("years")} for e in c.education or []]
    if not prof.experience:
        prof.experience = [{"place": e.get("place"), "role": e.get("role"), "years": e.get("period")} for e in c.experience or []]
    photo = await db.scalar(select(CandidateFile).where(CandidateFile.candidate_id == c.id, CandidateFile.file_key.op("~")(r"\.(jpg|png)$"),
                                                        CandidateFile.kind == "other"))
    if photo and not prof.photo_key:
        prof.photo_key = photo.file_key
    if fp:
        fp.user_id = u.id
    cfg_fields = (await svc.config(db))["hire_fields"]
    hd = dict(c.hire_data or {})
    iban = (body.hire_data.get("iban") or "").replace(" ", "").upper()
    if iban and not re.fullmatch(r"KZ[0-9A-Z]{18}", iban):
        raise bad_request("IBAN: KZ и 18 знаков")
    for k in HIRE_KEYS:
        val = iban if k == "iban" else (body.hire_data.get(k) or "").strip()[:500]
        if val:
            hd[k] = contract_svc.seal(val)
    c.hire_data = hd
    c.user_id, c.hired_at, c.employment_status = u.id, now(), "onboarding"
    code = await _contract_code(db, body.contract, body.position, c)
    probation = body.probation if body.probation_months is None else (svc.months_ru(body.probation_months) if body.probation_months
                                                                        else "без испытательного срока")
    c.offer = {**c.offer, "position": body.position, "salary": body.salary, "pay_scheme": body.pay_scheme, "start": body.start.isoformat(),
               "probation": probation, "probation_months": body.probation_months, "branch_id": body.branch_ids[0],
               "terms": _terms(body.terms), "contract": code}
    c.branch_id = c.branch_id or body.branch_ids[0]
    await _set_stage(db, c, await svc.stage(db, "hired"), actor.id, f"{body.position}, выход {svc.dmy(body.start)}")
    await svc.close_tasks(db, c)
    await db.flush()
    if u.salary and u.pay_scheme != "rates":
        from app.services.clock import period_of
        from app.services.payroll import accrue_salary
        await accrue_salary(db, u, period_of(today()))
    year = today().year
    for kind in svc.DOC_KINDS:
        seq, number = await svc.next_number(db, kind, year)
        db.add(HrDocument(kind=kind, number=number, seq=seq, year=year, doc_date=today(), user_id=u.id, candidate_id=c.id,
                          branch_id=body.branch_ids[0], created_by=actor.id, template=code if kind == "labour_contract" else None))
    await db.flush()
    await _refresh_docs(db, c)
    from app.services.retention import _with_role, branch_admins
    admins = await branch_admins(db, body.branch_ids[0])
    office = [uid for uid, br in await _with_role(db, Role.code == "office_manager") if body.branch_ids[0] in br]
    own = await svc.owners(db)
    due = svc.add_work_hours(now(), 24)
    await svc.task(db, c, "hired_admin", "Новый сотрудник: " + ("" if fp else "Face ID, ") + "пропуск, рабочее место", admins, due, creator=actor.id,
                   body=f"{body.position}, выход {svc.dmy(body.start)}" + ("" if fp else ". Face ID не привязан: привяжите в табеле."))
    await svc.task(db, c, "hired_print", "Распечатать приказ и трудовой договор", office or admins, due, creator=actor.id)
    await svc.task(db, c, "hired_sign", "Подписать приказ и трудовой договор", own, due, creator=actor.id)
    await write_audit(db, actor_id=actor.id, action="hiring.hire", entity="user", entity_id=u.id, ip=actor.ip,
                      after={"candidate": c.id, "roles": [r.code for r in roles], "branches": body.branch_ids, "position": body.position,
                             "hire_data": sorted(k for k in HIRE_KEYS if body.hire_data.get(k)), "face": bool(fp), "fields": len(cfg_fields)})
    await db.commit()
    return await card(c.id, db, actor)


async def _refresh_docs(db: DB, c: Candidate) -> None:
    for d in await db.scalars(select(HrDocument).where(HrDocument.candidate_id == c.id, HrDocument.status.in_(("waiting", "ready")))):
        d.status = "ready" if await svc.ready(db, d) else "waiting"


class HireDataIn(In):
    doc: str | None = Field(default=None, max_length=500)
    iin: str | None = Field(default=None, max_length=12)
    address: str | None = Field(default=None, max_length=500)
    iban: str | None = Field(default=None, max_length=34)


@router.put("/hiring/candidates/{cid}/hire-data")
async def put_hire_data(cid: int, body: HireDataIn, db: DB, actor: Actor = require("hiring", "pii")) -> dict:
    c, _ = await _candidate(db, actor, cid)
    if body.iin and not contract_svc.iin_ok(body.iin):
        raise bad_request("ИИН: 12 цифр")
    if body.iban and not re.fullmatch(r"KZ[0-9A-Z]{18}", body.iban.replace(" ", "").upper()):
        raise bad_request("IBAN: KZ и 18 знаков")
    if body.iban:
        body.iban = body.iban.replace(" ", "").upper()
    hd = dict(c.hire_data or {})
    for k, val in body.model_dump(exclude_unset=True).items():
        if val:
            hd[k] = contract_svc.seal(val.strip())
        else:
            hd.pop(k, None)
    c.hire_data = hd
    await _refresh_docs(db, c)
    await write_audit(db, actor_id=actor.id, action="hiring.pii", entity="hire_candidate", entity_id=c.id, ip=actor.ip,
                      after={"fields": sorted(body.model_dump(exclude_unset=True))})
    await db.commit()
    return {"ok": True}


class TermsIn(In):
    contract: str | None = Field(default=None, max_length=40)
    probation_months: int | None = Field(default=None, ge=0, le=6)
    terms: dict[str, str] = {}


@router.put("/hiring/candidates/{cid}/terms")
async def put_terms(cid: int, body: TermsIn, db: DB, actor: Actor = require_staff()) -> dict:
    """After «Принять»: the contract blank and the terms it asks, while the documents are not signed."""
    c = await db.get(Candidate, cid)
    if c is None or not c.hired_at:
        raise not_found("Принятый кандидат")
    await _need_hire(db, actor, c)
    offer = dict(c.offer or {})
    offer["terms"] = _terms(body.terms)
    if body.probation_months is not None:
        offer["probation_months"] = body.probation_months
        offer["probation"] = svc.months_ru(body.probation_months) if body.probation_months else "без испытательного срока"
    code = await _contract_code(db, body.contract, offer.get("position") or "", c) if body.contract else offer.get("contract")
    offer["contract"] = code
    c.offer = offer
    for d in await db.scalars(select(HrDocument).where(HrDocument.candidate_id == c.id, HrDocument.kind == "labour_contract",
                                                       HrDocument.status.in_(("waiting", "ready")))):
        d.template = code
    await db.flush()
    await _refresh_docs(db, c)
    await write_audit(db, actor_id=actor.id, action="hiring.terms", entity="hire_candidate", entity_id=c.id, ip=actor.ip,
                      after={"contract": code, "terms": sorted(offer["terms"])})
    await db.commit()
    return await card(c.id, db, actor)


# ---------- HR documents ----------
async def _doc(db: DB, actor: Actor, did: int) -> HrDocument:
    d = await db.get(HrDocument, did)
    if d is None:
        raise not_found("Документ")
    await _need_hire(db, actor, None, "docs")
    if not actor.can("hiring", "docs") and d.branch_id not in actor.branch_ids:
        raise forbidden("Нет доступа к этому филиалу")
    return d


async def _doc_out(db: DB, d: HrDocument) -> dict:
    v, missing = await svc.doc_values(db, d)
    t = await svc.doc_template(db, d)
    return {"id": d.id, "kind": d.kind, "kind_name": svc.DOC_KINDS.get(d.kind, d.kind), "number": d.number, "doc_date": d.doc_date,
            "status": d.status, "employee": v["employee_name"], "position": v["position"], "branch_id": d.branch_id,
            "user_id": d.user_id, "candidate_id": d.candidate_id, "missing": missing, "has_scan": bool(d.scan_path),
            "void_reason": d.void_reason, "signed_at": d.signed_at, "has_template": bool(t),
            "template": d.template, "template_title": (t or {}).get("title")}


@router.get("/hiring/docs")
async def docs(db: DB, actor: Actor = require_staff(), kind: str | None = None, status: str | None = None) -> list[dict]:
    await _need_hire(db, actor, None, "docs")
    q = select(HrDocument).order_by(HrDocument.id.desc())
    if not actor.can("hiring", "docs"):
        q = q.where(HrDocument.branch_id.in_(actor.branch_ids or {0}))
    if kind:
        q = q.where(HrDocument.kind == kind)
    if status:
        q = q.where(HrDocument.status == status)
    return [await _doc_out(db, d) for d in await db.scalars(q.limit(300))]


@router.get("/hiring/docs/{did}/pdf")
async def doc_pdf(did: int, db: DB, actor: Actor = require_staff()) -> Response:
    d = await _doc(db, actor, did)
    t = await svc.doc_template(db, d)
    raw = await svc.template_bytes(db, d.kind, t=t) if t else None
    if raw is None:
        raise bad_request("Загрузите шаблон в настройках найма")
    v, _ = await svc.doc_values(db, d) if d.status != "signed" or not d.data else (d.data, [])
    v = {k: (val or contract_doc.BLANK) for k, val in v.items()}
    pdf = contract_doc.render(raw, v, f"{svc.DOC_KINDS.get(d.kind, '')} № {d.number}")
    await write_audit(db, actor_id=actor.id, action="hiring.doc_view", entity="hr_document", entity_id=d.id, ip=actor.ip)
    await db.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(d.number)}.pdf",
                                                                 "Cache-Control": "no-store"})


def _scan_dir() -> str:
    return os.path.join(get_settings().storage_dir, "hr", "scans")


@router.post("/hiring/docs/{did}/scan")
async def doc_scan(did: int, db: DB, file: UploadFile = File(...), actor: Actor = require_staff()) -> dict:
    d = await _doc(db, actor, did)
    if d.status == "void":
        raise bad_request("Документ аннулирован")
    data = await file.read(SCAN_MAX + 1)
    if len(data) > SCAN_MAX:
        raise bad_request("Файл больше 10 МБ")
    kind = next((val for k, val in SCAN_TYPES.items() if data.startswith(k)), None)
    if kind is None:
        raise bad_request("Можно PDF, JPG или PNG")
    os.makedirs(_scan_dir(), mode=0o700, exist_ok=True)
    name = f"{d.id}-{secrets.token_hex(8)}{kind[1]}"
    with open(os.path.join(_scan_dir(), name), "wb") as f:
        f.write(data)
    d.data, _ = await svc.doc_values(db, d)
    d.scan_path, d.scan_name, d.status, d.signed_at = name, kind[0], "signed", now()
    if d.kind == "hire_order" and d.candidate_id:
        c = await db.get(Candidate, d.candidate_id)
        if c:
            c.employment_status = "working"
            await svc.event(db, c, "hired", f"Подписанный приказ № {d.number} загружен: «Работает»", actor.id)
            await svc.close_tasks(db, c, "hired_sign", "hired_print")
    await write_audit(db, actor_id=actor.id, action="hiring.doc_scan", entity="hr_document", entity_id=d.id, ip=actor.ip)
    await db.commit()
    return await _doc_out(db, d)


@router.get("/hiring/docs/{did}/scan")
async def doc_scan_get(did: int, db: DB, actor: Actor = require_staff()) -> Response:
    d = await _doc(db, actor, did)
    if not d.scan_path:
        raise not_found("Скан")
    path = os.path.join(_scan_dir(), os.path.basename(d.scan_path))
    if not os.path.isfile(path):
        raise not_found("Скан")
    with open(path, "rb") as f:
        data = f.read()
    await write_audit(db, actor_id=actor.id, action="hiring.doc_view", entity="hr_document", entity_id=d.id, ip=actor.ip, after={"scan": True})
    await db.commit()
    return Response(data, media_type=d.scan_name or "application/pdf", headers={"Cache-Control": "no-store"})


class VoidIn(In):
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/hiring/docs/{did}/void")
async def doc_void(did: int, body: VoidIn, db: DB, actor: Actor = require_staff()) -> dict:
    d = await _doc(db, actor, did)
    d.status, d.void_reason = "void", body.reason
    await write_audit(db, actor_id=actor.id, action="hiring.doc_void", entity="hr_document", entity_id=d.id, ip=actor.ip, after={"reason": body.reason})
    await db.commit()
    return await _doc_out(db, d)


@router.post("/hiring/docs/{did}/refresh")
async def doc_refresh(did: int, db: DB, actor: Actor = require_staff()) -> dict:
    d = await _doc(db, actor, did)
    if d.status == "waiting" and await svc.ready(db, d):
        d.status = "ready"
        await db.commit()
    return await _doc_out(db, d)


@router.post("/hiring/templates/{kind}")
async def upload_template(kind: str, db: DB, file: UploadFile = File(...), code: str | None = Form(default=None),
                          title: str | None = Form(default=None), actor: Actor = require("hiring", "docs")) -> dict:
    """The order's blank, or a labour-contract blank for one position (code + title, e.g. teacher «Преподаватель»)."""
    if kind not in svc.DOC_KINDS:
        raise not_found("Тип документа")
    code = (code or "").strip().lower() or None
    if code and not (title or "").strip() and not await svc.template(db, kind, code):
        raise bad_request("Укажите должность бланка")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise bad_request("Файл больше 5 МБ")
    try:
        t = await svc.save_template(db, kind, raw, file.filename or "шаблон.docx", actor.id, code, title)
    except contract_doc.TemplateError as e:
        raise bad_request(str(e)) from None
    await write_audit(db, actor_id=actor.id, action="hiring.template", entity="setting", entity_id=None, ip=actor.ip,
                      after={"kind": kind, "code": code, "version": t["version"]})
    if code:  # the documents not signed yet that wait for this blank
        for d in await db.scalars(select(HrDocument).where(HrDocument.template == code, HrDocument.status.in_(("waiting", "ready")))):
            d.status = "ready" if await svc.ready(db, d) else "waiting"
    await db.commit()
    return t


@router.delete("/hiring/templates/labour_contract/{code}")
async def drop_template(code: str, db: DB, actor: Actor = require("hiring", "docs")) -> dict:
    if not await svc.template(db, "labour_contract", code):
        raise not_found("Бланк")
    await svc.drop_contract(db, code, actor.id)
    await write_audit(db, actor_id=actor.id, action="hiring.template_off", entity="setting", entity_id=None, ip=actor.ip, after={"code": code})
    await db.commit()
    return {"ok": True}


@router.get("/hiring/summary")
async def summary(db: DB, actor: Actor = require("hiring", "view")) -> dict:
    """Small numbers for the page head: open vacancies, new responses, interviews today, documents to sign."""
    st_new = await svc.stage(db, "new")
    start = datetime.combine(today(), datetime.min.time()).astimezone()
    return {
        "open": await db.scalar(select(func.count()).select_from(Vacancy).where(Vacancy.status == "open", Vacancy.archived_at.is_(None))),
        "new": await db.scalar(select(func.count()).select_from(Candidate).where(Candidate.stage_id == st_new.id, Candidate.archived_at.is_(None))),
        "today": sum(1 for i in await db.scalars(select(Interview).where(Interview.status == "planned", Interview.starts_at >= start - timedelta(hours=6),
                                                                         Interview.starts_at < start + timedelta(days=2)))
                     if local(i.starts_at).date() == today()),
        "to_sign": await db.scalar(select(func.count()).select_from(HrDocument).where(HrDocument.status.in_(("waiting", "ready")))),
        "network": actor.scope("hiring", "view") == NETWORK,
    }
