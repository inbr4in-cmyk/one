"""Certificates after a passed Final Test (owner's ТЗ, 17.12.2026): the list and PDF for staff (student scope) and for
the student / parent in the cabinet, revoke and «обновить имя» for the methodist or branch admin, all certificates of
one test session in one PDF, and the public check page behind the QR (no scores, no contacts)."""
from datetime import date
import io

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, CurrentActor, require_staff
from app.core.errors import forbidden, not_found
from app.core.schemas import In
from app.models import Certificate, Student, TestSession
from app.modules.portal.access import portal_student
from app.modules.students.scope import get_student_scoped
from app.services import certificate_pdf, certificates as svc

router = APIRouter(tags=["certificates"])


def _out(c: Certificate) -> dict:
    d = c.data or {}
    return {"id": c.id, "level_name": d.get("level_name"), "level_code": d.get("level_code"), "student_name": d.get("student_name"),
            "score": d.get("score"), "max_score": d.get("max_score"), "test_date": d.get("test_date"),
            "issue_date": d.get("issue_date"), "teacher_name": d.get("teacher_name"), "next_level": d.get("next_level"),
            "issued_at": c.issued_at, "revoked_at": c.revoked_at, "revoke_reason": c.revoke_reason,
            "verify_url": svc.verify_url(c.token)}


def _pdf(c: Certificate) -> bytes:
    return certificate_pdf.render(c.data, svc.verify_url(c.token), svc.site().split("://", 1)[-1])


def _file(data: bytes, name: str) -> StreamingResponse:
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


def _manager(actor) -> bool:
    return actor.can("students", "archive") or actor.can("methodist", "edit")


async def _staff_cert(db, actor, cert_id: int) -> Certificate:
    c = await db.get(Certificate, cert_id)
    if c is None:
        raise not_found("Сертификат")
    await get_student_scoped(db, actor, c.student_id)  # same 404 for «not yours»
    return c


@router.get("/students/{student_id}/certificates", dependencies=[require_staff()])
async def student_certificates(student_id: int, db: DB, actor: CurrentActor):
    await get_student_scoped(db, actor, student_id)
    rows = await db.scalars(select(Certificate).where(Certificate.student_id == student_id).order_by(Certificate.issued_at.desc()))
    return {"items": [_out(c) for c in rows], "can_manage": _manager(actor)}


@router.get("/certificates/{cert_id}/pdf", dependencies=[require_staff()])
async def certificate_pdf_staff(cert_id: int, db: DB, actor: CurrentActor):
    c = await _staff_cert(db, actor, cert_id)
    if c.revoked_at:
        raise forbidden("Сертификат отозван")
    await write_audit(db, actor_id=actor.id, action="certificate.download", entity="student", entity_id=c.student_id,
                      branch_id=c.branch_id, after={"certificate": c.id})
    await db.commit()
    return _file(_pdf(c), svc.file_name(c))


class RevokeIn(In):
    reason: str = Field(min_length=3, max_length=255)


@router.post("/certificates/{cert_id}/revoke", dependencies=[require_staff()])
async def certificate_revoke(cert_id: int, body: RevokeIn, db: DB, actor: CurrentActor):
    if not _manager(actor):
        raise forbidden()
    c = await _staff_cert(db, actor, cert_id)
    if c.revoked_at is None:
        await svc.revoke(db, c, body.reason.strip(), actor.id)
        await db.commit()
    return _out(c)


@router.post("/certificates/{cert_id}/refresh-name", dependencies=[require_staff()])
async def certificate_refresh_name(cert_id: int, db: DB, actor: CurrentActor):
    """After the Latin name was corrected in the student card: print the new one (the rest stays as issued)."""
    if not _manager(actor):
        raise forbidden()
    c = await _staff_cert(db, actor, cert_id)
    s = await db.get(Student, c.student_id)
    new = await svc.name_en(db, s)
    if c.data.get("student_name") != new:
        old = c.data.get("student_name")
        c.data = {**c.data, "student_name": new}
        await write_audit(db, actor_id=actor.id, action="certificate.name", entity="student", entity_id=s.id,
                          branch_id=c.branch_id, before={"name": old}, after={"name": new})
    await db.commit()
    return _out(c)


@router.get("/test-sessions/{session_id}/certificates.pdf", dependencies=[require_staff()])
async def session_certificates(session_id: int, db: DB, actor: CurrentActor):
    """Every valid certificate of one Final Test session in one file, to print them all at once."""
    ts = await db.get(TestSession, session_id)
    if ts is None:
        raise not_found("Тест")
    from app.models import Attempt
    rows = list(await db.scalars(select(Certificate).join(Attempt, Attempt.id == Certificate.attempt_id)
                                 .where(Attempt.session_id == ts.id, Certificate.revoked_at.is_(None))
                                 .order_by(Certificate.id)))
    mine = []
    for c in rows:
        try:
            await get_student_scoped(db, actor, c.student_id)
            mine.append(c)
        except Exception:  # noqa: BLE001 - a student outside my scope is just left out
            continue
    if not mine:
        raise not_found("Сертификаты")
    await write_audit(db, actor_id=actor.id, action="certificate.download", entity="test_session", entity_id=ts.id,
                      branch_id=ts.branch_id, after={"count": len(mine)})
    await db.commit()
    return _file(certificate_pdf.merge([_pdf(c) for c in mine]), f"Certificates_{date.today():%Y%m%d}_{ts.id}.pdf")


# ---- cabinet (student / parent)

@router.get("/portal/students/{student_id}/certificates")
async def portal_certificates(student_id: int, db: DB, actor: CurrentActor):
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    rows = await db.scalars(select(Certificate).where(Certificate.student_id == s.id, Certificate.revoked_at.is_(None))
                            .order_by(Certificate.issued_at.desc()))
    return {"items": [{k: v for k, v in _out(c).items() if k not in ("revoke_reason", "revoked_at")} for c in rows]}


@router.get("/portal/certificates/{cert_id}/pdf")
async def portal_certificate_pdf(cert_id: int, db: DB, actor: CurrentActor):
    c = await db.get(Certificate, cert_id)
    if c is None or c.revoked_at:
        raise not_found("Сертификат")
    await portal_student(db, actor, c.student_id, allow_blocked=True)
    return _file(_pdf(c), svc.file_name(c))


# ---- public check behind the QR

@router.get("/public/certificates/{token}")
async def certificate_check(token: str, db: DB):
    c = await db.scalar(select(Certificate).where(Certificate.token == token[:32])) if 8 <= len(token) <= 32 else None
    if c is None:
        raise not_found("Сертификат")
    d = c.data or {}
    return {"valid": c.revoked_at is None, "student_name": d.get("student_name"), "level_name": d.get("level_name"),
            "level_code": d.get("level_code"), "test_date": d.get("test_date"), "issue_date": d.get("issue_date"),
            "branch_name": d.get("branch_name"), "school": "One English"}
