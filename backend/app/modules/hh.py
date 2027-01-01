"""hh.kz settings for «Найм» (owner 27.12.2026): owner only. The Client Secret and the tokens never leave the server."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, forbidden, not_found
from app.core.ratelimit import hit
from app.core.schemas import In
from app.models.hiring import Vacancy
from app.services import hh

router = APIRouter(tags=["hh"])


def _owner(actor: Actor) -> None:
    if not actor.is_owner:
        raise forbidden("Только владелец")


async def _out(db: DB) -> dict:
    v = await hh.state(db)
    linked = [{"id": x.id, "title": x.title, "hh_id": x.hh_id, "status": x.status}
              for x in await db.scalars(select(Vacancy).where(Vacancy.archived_at.is_(None)).order_by(Vacancy.id))]
    return {**hh.public(v), "answer": hh.answer_cfg(v), "vacancies": linked}


@router.get("/hh")
async def get_state(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    return await _out(db)


class AppIn(In):
    client_id: str = Field(default="", max_length=128)
    client_secret: str | None = Field(default=None, max_length=256)  # write-only; empty keeps the saved one
    invite: bool = True
    reject: bool = True
    invite_text: str = Field(default="", max_length=2000)
    reject_text: str = Field(default="", max_length=2000)


@router.put("/hh")
async def save(body: AppIn, db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await hit(f"hh-save:{actor.id}", 30, 3600)
    await hh.set_app(db, body.client_id, body.client_secret)
    await hh.set_answer(db, body.invite, body.reject, body.invite_text, body.reject_text)
    await write_audit(db, actor_id=actor.id, action="hh.settings", entity="setting", entity_id=None, ip=actor.ip,
                      after={"client_id": bool(body.client_id), "secret_changed": bool(body.client_secret),
                             "invite": body.invite, "reject": body.reject})
    await db.commit()
    return await _out(db)


@router.get("/hh/connect")
async def connect(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await hit(f"hh-connect:{actor.id}", 20, 3600)
    try:
        url = await hh.authorize_url(db)
    except hh.HHError as e:
        raise bad_request(str(e)) from e
    await write_audit(db, actor_id=actor.id, action="hh.connect", entity="setting", entity_id=None, ip=actor.ip)
    await db.commit()
    return {"url": url}


@router.get("/hh/callback", include_in_schema=False)
async def callback(request: Request, db: DB, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    """hh.kz sends the owner's browser back here. No session here: the one-time state from «Подключить» is the check."""
    ip = request.client.host if request.client else "-"
    await hit(f"hh-callback:{ip}", 20, 3600)
    back = get_settings().site_url.rstrip("/") + "/hiring?tab=settings&hh="
    if error or not code:
        return RedirectResponse(back + "denied", 302)
    try:
        v = await hh.callback(db, code, state)
    except hh.HHError as e:
        await db.rollback()
        await hh.note_error(db, str(e))
        await db.commit()
        return RedirectResponse(back + "error", 302)
    await write_audit(db, actor_id=None, action="hh.connected", entity="setting", entity_id=None, ip=ip,
                      after={"employer_id": v.get("employer_id")})
    await db.commit()
    return RedirectResponse(back + "ok", 302)


@router.post("/hh/disconnect")
async def disconnect(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await hh.disconnect(db)
    await write_audit(db, actor_id=actor.id, action="hh.disconnect", entity="setting", entity_id=None, ip=actor.ip)
    await db.commit()
    return await _out(db)


@router.get("/hh/vacancies")
async def hh_vacancies(db: DB, actor: Actor = require_staff()) -> list[dict]:
    _owner(actor)
    await hit(f"hh-vac:{actor.id}", 60, 3600)
    try:
        out = await hh.vacancies(db)
    except hh.HHError as e:
        raise bad_request(str(e)) from e
    await db.commit()  # a refreshed token is kept
    return out


class LinkIn(In):
    hh_id: str | None = Field(default=None, max_length=20, pattern=r"^[0-9]*$")


@router.put("/hh/link/{vacancy_id}")
async def link(vacancy_id: int, body: LinkIn, db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    v = await db.get(Vacancy, vacancy_id)
    if v is None or v.archived_at:
        raise not_found("Вакансия")
    hid = body.hh_id or None
    if hid and await db.scalar(select(Vacancy.id).where(Vacancy.hh_id == hid, Vacancy.id != v.id, Vacancy.archived_at.is_(None))):
        raise bad_request("Эта вакансия hh.kz уже связана с другой")
    before = v.hh_id
    v.hh_id = hid
    if hid:
        v.hh_url = f"https://hh.kz/vacancy/{hid}"
    await write_audit(db, actor_id=actor.id, action="hh.link", entity="hire_vacancy", entity_id=v.id, ip=actor.ip,
                      before={"hh_id": before}, after={"hh_id": hid})
    await db.commit()
    return await _out(db)


@router.post("/hh/sync")
async def sync(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await hit(f"hh-sync:{actor.id}", 20, 3600)
    res = await hh.poll(db)
    await write_audit(db, actor_id=actor.id, action="hh.sync", entity="setting", entity_id=None, ip=actor.ip, after=res)
    await db.commit()
    return {**res, "state": await _out(db)}
