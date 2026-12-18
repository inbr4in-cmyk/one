"""Договоры учеников (owner's ТЗ 15.12.2026; owner 17.12.2026: for every student automatically, old ones too).

Staff of the branch (contracts.view / edit: branch admin, office manager; the owner everywhere): see the contract with
what is still missing, type the customer's data (ИИН is stored encrypted), print the PDF, upload the signed scan.
The owner (contracts.manage) uploads the Word template and can terminate a contract. Teachers, sales, SMM and the
methodist have no access. The PDF is never public: it opens only after sign-in, and every view is in the audit log."""
import os
import secrets
from datetime import date

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict, not_found
from app.core.schemas import In
from app.models import Contract, Student
from app.modules.students.scope import get_student_scoped
from app.services import contract as svc
from app.services import contract_doc
from app.services.clock import local, now

router = APIRouter(tags=["contracts"])
SCAN_MAX = 10 * 1024 * 1024
SCAN_TYPES = {b"%PDF": ("application/pdf", ".pdf"), b"\x89PNG": ("image/png", ".png"), b"\xff\xd8\xff": ("image/jpeg", ".jpg")}
TEMPLATE_MAX = 5 * 1024 * 1024


def _out(c: Contract, student: str | None = None, cust: dict | None = None) -> dict:
    iin = (cust or {}).get("iin") or ""
    return {"id": c.id, "student_id": c.student_id, "student": student, "branch_id": c.branch_id, "number": c.number,
            "contract_date": c.contract_date, "date_source": c.date_source, "status": c.status,
            "missing": [{"key": m, "text": svc.MISSING_TEXT.get(m, m)} for m in (c.missing or [])],
            "book_kind": c.book_kind, "photo_ok": c.photo_ok, "has_scan": bool(c.scan_path), "signed_at": c.signed_at,
            "terminated_on": c.terminated_on, "terminate_reason": c.terminate_reason,
            "customer": None if cust is None else {**{k: cust.get(k) for k in ("name", "phone", "relation", "document", "address", "self", "by_age")},
                                                  "iin_tail": ("•••••••• " + iin[-4:]) if iin else None, "has_iin": bool(iin)}}


async def _student(db, actor: Actor, student_id: int, action: str = "view") -> Student:
    s = await get_student_scoped(db, actor, student_id)
    actor.ensure_branch("contracts", action, s.branch_id)
    return s


async def _contract(db, actor: Actor, contract_id: int, action: str = "view") -> tuple[Contract, Student]:
    c = await db.get(Contract, contract_id)
    if c is None:
        raise not_found("Договор")
    allowed = actor.branches_for("contracts", action)
    if allowed is not None and c.branch_id not in allowed:
        raise not_found("Договор")
    return c, await db.get(Student, c.student_id)


@router.get("/students/{student_id}/contract")
async def student_contract(student_id: int, db: DB, actor: Actor = require("contracts", "view")) -> dict:
    s = await _student(db, actor, student_id)
    c = await svc.ensure(db, s, actor.id)
    if c is None:
        return {"contract": None, "reason": "Договор появится, когда ученик начнёт учиться"}
    v, _ = await svc.refresh(db, c, s)
    cust = await svc._customer(db, s, c)
    await db.commit()
    return {"contract": _out(c, s.full_name, cust), "preview": {k: v.get(k) for k in (
        "level_name", "format_name", "group_schedule", "package_name", "lessons_count", "total_amount", "book_text",
        "first_lesson_date", "end_date")}, "can_edit": actor.can("contracts", "edit") and c.status not in ("signed", "terminated"),
        "can_manage": actor.can("contracts", "manage")}


class CustomerIn(In):
    self_customer: bool | None = None  # an adult student signs for himself
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    relation: str | None = Field(default=None, max_length=60)
    iin: str | None = Field(default=None, max_length=12)
    document: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=255)
    book_kind: str | None = Field(default=None, pattern="^(paid|free|none|)$")
    photo_ok: bool | None = None
    contract_date: date | None = None


@router.put("/students/{student_id}/contract")
async def save_customer(student_id: int, body: CustomerIn, db: DB, actor: Actor = require("contracts", "edit")) -> dict:
    s = await _student(db, actor, student_id, "edit")
    c = await svc.ensure(db, s, actor.id)
    if c is None:
        raise bad_request("Договор появится, когда ученик начнёт учиться")
    if c.status in ("signed", "terminated"):
        raise conflict("Подписанный договор не меняется: новые условия оформляются дополнительным соглашением")
    cust = dict(c.customer or {})
    data = body.model_dump(exclude_unset=True)
    if "self_customer" in data:
        cust["self"] = bool(data["self_customer"])
    for k in ("name", "phone", "relation", "document", "address"):
        if k in data:
            cust[k] = (data[k] or "").strip() or None
    if "iin" in data:
        iin = (data["iin"] or "").strip()
        if iin and not svc.iin_ok(iin):
            raise bad_request("ИИН: 12 цифр, проверьте номер")
        cust["iin"] = svc.seal(iin) if iin else None
    if "book_kind" in data:
        c.book_kind = data["book_kind"] or None
    if "photo_ok" in data:
        c.photo_ok = data["photo_ok"]
    if data.get("contract_date"):
        if not date(2015, 1, 1) <= data["contract_date"] <= local(now()).date():
            raise bad_request("Неверная дата договора")
        c.contract_date, c.date_source = data["contract_date"], "card"
        s.contract_date = data["contract_date"]
    c.customer = cust
    await svc.refresh(db, c, s)
    await write_audit(db, actor_id=actor.id, action="contract.edit", entity="student", entity_id=s.id, branch_id=s.branch_id, ip=actor.ip,
                      after={"contract": c.id, "fields": sorted(k for k in data if k != "iin") + (["iin"] if "iin" in data else [])})
    await db.commit()
    return await student_contract(student_id, db, actor)


@router.get("/contracts/{contract_id}/pdf")
async def contract_pdf(contract_id: int, db: DB, actor: Actor = require("contracts", "view")) -> Response:
    c, s = await _contract(db, actor, contract_id)
    t = await svc.template_bytes(db)
    if t is None:
        raise bad_request("Шаблон договора ещё не загружен: директор загружает его в разделе «Договоры»")
    v, _ = await svc.refresh(db, c, s)
    pdf = contract_doc.render(t[0], v, f"Договор № {c.number}")
    await write_audit(db, actor_id=actor.id, action="contract.download", entity="student", entity_id=c.student_id,
                      branch_id=c.branch_id, ip=actor.ip, after={"contract": c.id})
    await db.commit()
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="dogovor-{c.id}.pdf"', "Cache-Control": "no-store"})


def _scan_dir() -> str:
    return os.path.join(get_settings().storage_dir, "contracts", "scans")


@router.post("/contracts/{contract_id}/scan")
async def upload_scan(contract_id: int, db: DB, file: UploadFile = File(...), actor: Actor = require("contracts", "edit")) -> dict:
    """The signed paper contract: the contract becomes «Подписан» and its values are frozen."""
    c, s = await _contract(db, actor, contract_id, "edit")
    if c.status == "terminated":
        raise bad_request("Договор расторгнут")
    data = await file.read(SCAN_MAX + 1)
    if len(data) > SCAN_MAX:
        raise bad_request("Файл больше 10 МБ")
    kind = next((v for k, v in SCAN_TYPES.items() if data.startswith(k)), None)
    if kind is None:
        raise bad_request("Нужен PDF, JPG или PNG")
    if c.status != "signed":
        t = await svc.template_bytes(db)
        v, _ = await svc.refresh(db, c, s)
        c.data, c.template_version = v, t[1] if t else None
        c.pdf_hash = svc.pdf_hash(contract_doc.render(t[0], v, f"Договор № {c.number}")) if t else None
        c.status, c.signed_at, c.signed_by = "signed", now(), actor.id
    os.makedirs(_scan_dir(), mode=0o700, exist_ok=True)
    name = f"{c.id}-{secrets.token_hex(8)}{kind[1]}"
    with open(os.path.join(_scan_dir(), name), "wb") as f:
        f.write(data)
    c.scan_path, c.scan_name = name, kind[0]
    await write_audit(db, actor_id=actor.id, action="contract.signed", entity="student", entity_id=c.student_id, branch_id=c.branch_id,
                      ip=actor.ip, after={"contract": c.id, "number": c.number})
    await db.commit()
    return _out(c, s.full_name)


@router.get("/contracts/{contract_id}/scan")
async def get_scan(contract_id: int, db: DB, actor: Actor = require("contracts", "view")) -> Response:
    c, _ = await _contract(db, actor, contract_id)
    path = os.path.join(_scan_dir(), os.path.basename(c.scan_path or ""))
    if not c.scan_path or not os.path.isfile(path):
        raise not_found("Скан")
    with open(path, "rb") as f:
        data = f.read()
    await write_audit(db, actor_id=actor.id, action="contract.scan", entity="student", entity_id=c.student_id, branch_id=c.branch_id,
                      ip=actor.ip, after={"contract": c.id})
    await db.commit()
    return Response(data, media_type=c.scan_name or "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="dogovor-{c.id}{os.path.splitext(path)[1]}"', "Cache-Control": "no-store"})


class TerminateIn(In):
    on: date
    reason: str = Field(min_length=3, max_length=255)


@router.post("/contracts/{contract_id}/terminate")
async def terminate(contract_id: int, body: TerminateIn, db: DB, actor: Actor = require("contracts", "manage")) -> dict:
    c, s = await _contract(db, actor, contract_id, "manage")
    if c.status != "terminated":
        if not c.data:
            v, _ = await svc.refresh(db, c, s)
            c.data = v
        c.status, c.terminated_on, c.terminate_reason = "terminated", body.on, body.reason.strip()
        await write_audit(db, actor_id=actor.id, action="contract.terminate", entity="student", entity_id=c.student_id,
                          branch_id=c.branch_id, ip=actor.ip, after={"contract": c.id, "on": str(body.on), "reason": c.terminate_reason})
        await db.commit()
    return _out(c, s.full_name)


@router.get("/contracts")
async def journal(db: DB, actor: Actor = require("contracts", "view"), q: str | None = None, branch_id: int | None = None,
                  status: str | None = None, limit: int = 300) -> dict:
    query = select(Contract, Student.full_name).join(Student, Student.id == Contract.student_id)
    allowed = actor.branches_for("contracts", "view")
    if allowed is not None:
        query = query.where(Contract.branch_id.in_(allowed or {0}))
    if branch_id:
        query = query.where(Contract.branch_id == branch_id)
    counts = dict((await db.execute(query.with_only_columns(Contract.status, func.count()).group_by(Contract.status))).all())
    if status in ("waiting", "ready", "signed", "terminated"):
        query = query.where(Contract.status == status)
    if q and q.strip():
        like = f"%{q.strip()[:60]}%"
        query = query.where(or_(Student.full_name.ilike(like), Contract.number.ilike(like)))
    rows = (await db.execute(query.order_by(Contract.id.desc()).limit(max(1, min(limit, 1000))))).all()
    return {"items": [_out(c, n) for c, n in rows], "counts": counts, "template": await svc.template(db),
            "can_manage": actor.can("contracts", "manage")}


@router.post("/contracts/template")
async def upload_template(db: DB, file: UploadFile = File(...), actor: Actor = require("contracts", "manage")) -> dict:
    raw = await file.read(TEMPLATE_MAX + 1)
    if len(raw) > TEMPLATE_MAX:
        raise bad_request("Файл больше 5 МБ")
    try:
        t = await svc.save_template(db, raw, file.filename or "template.docx", actor.id)
    except contract_doc.TemplateError as e:
        raise bad_request(str(e)) from e
    await write_audit(db, actor_id=actor.id, action="contract.template", entity="setting", entity_id=None, ip=actor.ip,
                      after={"version": t["version"], "name": t["name"]})
    await db.commit()
    return t
