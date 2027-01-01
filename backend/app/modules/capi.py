"""Настройки → «Meta CAPI» (owner, 24.12.2026): the dataset (pixel) id, the token, a test code, «Проверить» and the
last events sent to Meta. The owner only. The token is write-only: only its last 4 signs come back."""
import re

import httpx
from fastapi import APIRouter
from pydantic import Field

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, conflict, forbidden
from app.core.ratelimit import hit
from app.core.schemas import In
from app.services import capi

router = APIRouter(tags=["capi"])


def _owner(actor: Actor) -> None:
    if not actor.is_owner:
        raise forbidden("Только владелец")


async def _state(db: DB) -> dict:
    cfg = await capi.config(db)
    return {"config": {k: cfg.get(k) for k in ("enabled", "dataset_id", "test_code")}, "since": cfg.get("since"),
            "token": await capi.token_info(db), "stats": await capi.stats(db), "recent": await capi.recent(db),
            "instagram": bool(get_settings().ig_page_id)}


@router.get("/capi")
async def state(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    return await _state(db)


class CfgIn(In):
    enabled: bool = False
    dataset_id: str = Field(default="", max_length=24)
    test_code: str = Field(default="", max_length=40)


@router.put("/capi/settings")
async def put_settings(body: CfgIn, db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    ds, code = body.dataset_id.strip(), body.test_code.strip()
    if ds and not re.fullmatch(r"\d{6,20}", ds):
        raise bad_request("ID набора данных: только цифры")
    if code and not re.fullmatch(r"[A-Za-z0-9_\-]{3,40}", code):
        raise bad_request("Тестовый код: буквы и цифры, как в Events Manager")
    if body.enabled and (not ds or not (await capi.token_info(db))["set"]):
        raise bad_request("Сначала введите ID набора данных и токен")
    v = await capi.save_config(db, {"enabled": body.enabled, "dataset_id": ds, "test_code": code}, actor.id)
    await write_audit(db, actor_id=actor.id, action="capi.settings", entity="setting", entity_id=None, ip=actor.ip,
                      after={"enabled": v["enabled"], "dataset_id": ds, "test_code": bool(code)})
    await db.commit()
    return await _state(db)


class TokenIn(In):
    token: str = Field(min_length=30, max_length=600)


@router.put("/capi/token")
async def put_token(body: TokenIn, db: DB, actor: Actor = require_staff()) -> dict:
    """The token is checked with Meta on the dataset (read its id), then kept encrypted. It is never shown back."""
    _owner(actor)
    tok = body.token.strip()
    if not re.fullmatch(r"[A-Za-z0-9]{30,600}", tok):
        raise bad_request("Это не похоже на токен Meta (только буквы и цифры, без пробелов)")
    ds = (await capi.config(db)).get("dataset_id")
    if not ds:
        raise bad_request("Сначала сохраните ID набора данных")
    await hit(f"capi-token:{actor.id}", 10, 3600)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(f"https://graph.facebook.com/{get_settings().meta_graph_version}/{ds}",
                                 params={"fields": "id,name"}, headers={"Authorization": f"Bearer {tok}"})
    except httpx.HTTPError as e:
        raise conflict(f"Не удалось проверить токен: {type(e).__name__}") from None
    if r.status_code != 200:
        raise bad_request("Meta не принял токен для этого набора данных: проверьте ID и что токен создан в нём")
    await capi.set_token(db, tok, actor.id)
    await write_audit(db, actor_id=actor.id, action="capi.token", entity="setting", entity_id=None, ip=actor.ip,
                      after={"set": True, "tail": tok[-4:]})
    await db.commit()
    return await _state(db)


@router.delete("/capi/token")
async def delete_token(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await capi.set_token(db, None, actor.id)
    await capi.save_config(db, {"enabled": False}, actor.id)
    await write_audit(db, actor_id=actor.id, action="capi.token", entity="setting", entity_id=None, ip=actor.ip, after={"set": False})
    await db.commit()
    return await _state(db)


@router.post("/capi/check")
async def check(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await hit(f"capi-check:{actor.id}", 20, 3600)
    ok, err = await capi.check(db)
    await write_audit(db, actor_id=actor.id, action="capi.check", entity="setting", entity_id=None, ip=actor.ip, after={"ok": ok})
    await db.commit()
    return {"ok": ok, "error": err or None}


@router.post("/capi/retry")
async def retry(db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    n = await capi.retry(db)
    await db.commit()
    return {"retried": n, **await _state(db)}
