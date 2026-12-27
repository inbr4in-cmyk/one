"""hh.kz for «Найм» (owner 27.12.2026, ТЗ «Найм» §12).

The school's employer account on hh.kz is connected once by the owner (OAuth: the app's Client ID and Secret from
dev.hh.kz, then «Подключить hh.kz»). Then every 15 minutes the responses to the hh.kz vacancies linked to our vacancies
come into the funnel as «Новый отклик» (source hh), and the funnel answers back: «Собеседование назначено» invites the
applicant on hh.kz, «Отказ» sends the refusal. The API is api.hh.ru with host=hh.kz; the tokens are kept sealed."""
import logging
import secrets
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Setting
from app.models.hiring import Candidate, Vacancy
from app.services import contract as contract_svc
from app.services.clock import now

log = logging.getLogger(__name__)
API = "https://api.hh.ru"
AUTH = "https://hh.kz/oauth/authorize"
HOST = "hh.kz"
KEY = "hh"
UA = "OneEnglish/1.0 (https://english.inbrain.kz)"
INVITE = ("invitation", "interview", "phone_interview", "consider")
DISCARD = ("discard_by_employer", "discard")


class HHError(Exception):
    pass


def redirect_uri() -> str:
    return get_settings().site_url.rstrip("/") + "/api/hh/callback"


async def _row(db: AsyncSession) -> Setting:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    if row is None:
        row = Setting(key=KEY, value={"v": {}})
        db.add(row)
        await db.flush()
    return row


async def state(db: AsyncSession) -> dict:
    row = await db.scalar(select(Setting).where(Setting.key == KEY))
    v = (row.value or {}).get("v") if row else None
    return dict(v) if isinstance(v, dict) else {}


async def _save(db: AsyncSession, **kw) -> dict:
    row = await _row(db)
    v = {**((row.value or {}).get("v") or {}), **kw}
    row.value = {"v": {k: x for k, x in v.items() if x is not None}}
    await db.flush()
    return v


def public(v: dict) -> dict:
    """What the settings page may see: never the secret or the tokens."""
    return {"client_id": v.get("client_id") or "", "secret_set": bool(v.get("client_secret")), "connected": bool(v.get("refresh")),
            "employer_id": v.get("employer_id"), "employer_name": v.get("employer_name"), "manager": v.get("manager_name"),
            "last_poll": v.get("last_poll"), "last_error": v.get("last_error"), "redirect_uri": redirect_uri()}


async def set_app(db: AsyncSession, client_id: str | None, client_secret: str | None) -> dict:
    kw = {}
    if client_id is not None:
        kw["client_id"] = client_id.strip()
    if client_secret:
        kw["client_secret"] = contract_svc.seal(client_secret.strip())
    return await _save(db, **kw)


async def authorize_url(db: AsyncSession) -> str:
    v = await state(db)
    if not v.get("client_id") or not v.get("client_secret"):
        raise HHError("Сначала введите Client ID и Client Secret приложения hh.kz")
    st = secrets.token_urlsafe(24)
    await _save(db, oauth_state=st, oauth_state_at=now().isoformat())
    return AUTH + "?" + urlencode({"response_type": "code", "client_id": v["client_id"], "state": st, "redirect_uri": redirect_uri()})


INVITE_TEXT = "Здравствуйте! Спасибо за отклик. Приглашаем вас на собеседование в One English, мы свяжемся с вами, чтобы договориться о времени."
REJECT_TEXT = "Здравствуйте! Спасибо за отклик и интерес к One English. К сожалению, сейчас мы не готовы пригласить вас на эту вакансию."


def answer_cfg(v: dict) -> dict:
    a = v.get("answer") or {}
    return {"invite": a.get("invite", True), "reject": a.get("reject", True),
            "invite_text": a.get("invite_text") or INVITE_TEXT, "reject_text": a.get("reject_text") or REJECT_TEXT}


async def set_answer(db: AsyncSession, invite: bool, reject: bool, invite_text: str, reject_text: str) -> None:
    await _save(db, answer={"invite": invite, "reject": reject, "invite_text": invite_text.strip() or None,
                            "reject_text": reject_text.strip() or None})


async def note_error(db: AsyncSession, text: str) -> None:
    await _save(db, last_error=text[:300])


# ---------- HTTP ----------
async def _http(method: str, url: str, *, token: str | None = None, data: dict | None = None, params: dict | None = None,
                json: dict | None = None) -> httpx.Response:
    headers = {"HH-User-Agent": UA, "User-Agent": UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            return await cl.request(method, url, headers=headers, data=data, params=params, json=json)
    except httpx.HTTPError as e:
        raise HHError(f"hh.kz недоступен ({type(e).__name__})") from e


async def _token_call(v: dict, data: dict) -> dict:
    r = await _http("POST", API + "/token", data={**data, "client_id": v["client_id"],
                                                   "client_secret": contract_svc.unseal(v["client_secret"]) or ""})
    if r.status_code != 200:
        raise HHError(f"hh.kz не выдал доступ ({r.status_code})")
    return r.json()


async def _keep(db: AsyncSession, tok: dict) -> str:
    exp = now() + timedelta(seconds=int(tok.get("expires_in") or 3600) - 60)
    await _save(db, access=contract_svc.seal(tok["access_token"]), refresh=contract_svc.seal(tok["refresh_token"]),
                expires_at=exp.isoformat())
    return tok["access_token"]


async def callback(db: AsyncSession, code: str, st: str) -> dict:
    v = await state(db)
    at = datetime.fromisoformat(v["oauth_state_at"]) if v.get("oauth_state_at") else None
    if not v.get("oauth_state") or not secrets.compare_digest(v["oauth_state"], st or "") or not at or now() - at > timedelta(minutes=30):
        raise HHError("Ссылка входа устарела: нажмите «Подключить hh.kz» ещё раз")
    tok = await _token_call(v, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()})
    access = await _keep(db, tok)
    await _save(db, oauth_state=None, oauth_state_at=None)
    me = await _get(db, "/me", token=access)
    emp = me.get("employer") or {}
    if not emp.get("id"):
        raise HHError("Вошли не работодателем: нужен аккаунт работодателя hh.kz")
    mgr = me.get("manager") or {}
    return await _save(db, employer_id=str(emp["id"]), employer_name=emp.get("name"), manager_id=str(mgr.get("id") or ""),
                       manager_name=" ".join(x for x in (me.get("first_name"), me.get("last_name")) if x) or None, last_error=None)


async def disconnect(db: AsyncSession) -> None:
    row = await _row(db)
    v = dict((row.value or {}).get("v") or {})
    for k in ("access", "refresh", "expires_at", "employer_id", "employer_name", "manager_id", "manager_name"):
        v.pop(k, None)
    row.value = {"v": v}
    await db.flush()


async def access(db: AsyncSession) -> str:
    v = await state(db)
    if not v.get("refresh"):
        raise HHError("hh.kz не подключён")
    exp = datetime.fromisoformat(v["expires_at"]) if v.get("expires_at") else None
    if v.get("access") and exp and exp > now():
        return contract_svc.unseal(v["access"]) or ""
    tok = await _token_call(v, {"grant_type": "refresh_token", "refresh_token": contract_svc.unseal(v["refresh"]) or ""})
    return await _keep(db, tok)


async def _get(db: AsyncSession, path: str, params: dict | None = None, token: str | None = None) -> dict:
    r = await _http("GET", API + path if path.startswith("/") else path, token=token or await access(db),
                    params={**(params or {}), "host": HOST})
    if r.status_code != 200:
        raise HHError(f"hh.kz {path}: {r.status_code}")
    return r.json()


# ---------- vacancies ----------
async def vacancies(db: AsyncSession) -> list[dict]:
    """The employer's active vacancies on hh.kz, to link with ours."""
    v = await state(db)
    if not v.get("employer_id"):
        raise HHError("hh.kz не подключён")
    out, page = [], 0
    while page < 10:
        d = await _get(db, f"/employers/{v['employer_id']}/vacancies/active", {"page": page, "per_page": 50})
        out += [{"id": str(x["id"]), "name": x.get("name"), "area": (x.get("area") or {}).get("name"),
                 "url": x.get("alternate_url"), "responses": (x.get("counters") or {}).get("responses")} for x in d.get("items") or []]
        page += 1
        if page >= int(d.get("pages") or 1):
            break
    return out


# ---------- responses → candidates ----------
def _phone(resume: dict) -> str | None:
    for c in resume.get("contact") or []:
        if (c.get("type") or {}).get("id") == "cell" and isinstance(c.get("value"), dict):
            val = c["value"]
            return val.get("formatted") or "".join(str(val.get(k) or "") for k in ("country", "city", "number")) or None
    return None


def _email(resume: dict) -> str | None:
    for c in resume.get("contact") or []:
        if (c.get("type") or {}).get("id") == "email" and isinstance(c.get("value"), str):
            return c["value"][:255]
    return None


def _resume_fields(r: dict) -> dict:
    edu = []
    for e in ((r.get("education") or {}).get("primary") or [])[:5]:
        edu.append({"place": (e.get("name") or "")[:200], "what": (e.get("result") or e.get("organization") or "")[:200],
                    "years": str(e.get("year") or "")})
    exp = []
    for e in (r.get("experience") or [])[:8]:
        exp.append({"place": (e.get("company") or "")[:200], "role": (e.get("position") or "")[:200],
                    "period": f"{(e.get('start') or '')[:7]} – {(e.get('end') or '')[:7] or 'сейчас'}",
                    "note": (e.get("description") or "")[:1000]})
    langs = [x.get("id") for x in r.get("language") or [] if x.get("id") in ("rus", "kaz", "eng")]
    eng = next(((x.get("level") or {}).get("name") for x in r.get("language") or [] if x.get("id") == "eng"), None)
    sal = r.get("salary") or {}
    bd = None
    if r.get("birth_date"):
        try:
            bd = date.fromisoformat(r["birth_date"])
        except ValueError:
            bd = None
    return {"education": edu, "experience": exp, "languages": [{"rus": "ru", "kaz": "kk", "eng": "en"}[x] for x in langs],
            "english_claimed": eng, "birth_date": bd, "email": _email(r),
            "salary_expect": f"{sal.get('amount')} {sal.get('currency') or ''}".strip() if sal.get("amount") else None,
            "district": (r.get("area") or {}).get("name")}


async def _negotiations(db: AsyncSession, vacancy_hh_id: str) -> list[dict]:
    out, page = [], 0
    while page < 20:
        d = await _get(db, "/negotiations/response", {"vacancy_id": vacancy_hh_id, "page": page, "per_page": 50, "order_by": "created_at"})
        out += d.get("items") or []
        page += 1
        if page >= int(d.get("pages") or 1):
            break
    return out


async def poll(db: AsyncSession) -> dict:
    """New responses on the linked hh.kz vacancies become candidates (once each)."""
    from app.services import hiring as svc

    v = await state(db)
    if not v.get("refresh"):
        return {"skipped": "not connected"}
    added = seen = 0
    try:
        for vac in list(await db.scalars(select(Vacancy).where(Vacancy.hh_id.is_not(None), Vacancy.archived_at.is_(None),
                                                               Vacancy.status.in_(("open", "paused"))))):
            for n in await _negotiations(db, vac.hh_id):
                nid = str(n.get("id") or "")
                if not nid or await db.scalar(select(Candidate.id).where(Candidate.hh_negotiation_id == nid)):
                    seen += 1
                    continue
                short = n.get("resume") or {}
                full = short
                if short.get("url"):
                    try:
                        full = await _get(db, short["url"])
                    except HHError as e:  # the tariff may not open the resume: the short one is enough to start
                        log.info("hh resume %s: %s", short.get("id"), e)
                name = " ".join(x for x in (full.get("last_name"), full.get("first_name"), full.get("middle_name")) if x) or "Соискатель hh.kz"
                f = _resume_fields(full)
                phone = svc.phone_or_none(_phone(full))
                dup = await svc.duplicates(db, phone, f["email"])
                st = await svc.stage(db, "new")
                c = Candidate(full_name=name[:255], phone=phone, source="hh", vacancy_id=vac.id, hh_negotiation_id=nid,
                              hh_resume_id=str(short.get("id") or "")[:64] or None, stage_id=st.id, stage_changed_at=now(),
                              branch_id=vac.branch_ids[0] if len(vac.branch_ids or []) == 1 else None, owner_id=vac.owner_id,
                              consent_at=now(), consent_source="Отклик на hh.kz", tags=["hh.kz"],
                              **{k: val for k, val in f.items() if val not in (None, [], "")})
                db.add(c)
                await db.flush()
                title = (full.get("title") or "")[:200]
                await svc.event(db, c, "created", f"Отклик с hh.kz на «{vac.title}»" + (f": {title}" if title else "")
                                + (f"; совпадение: {dup[0]['name']}" if dup else "") + (f". Резюме: {short.get('alternate_url')}"
                                                                                         if short.get("alternate_url") else ""), None)
                await svc.on_new(db, c, None)
                added += 1
        await _save(db, last_poll=now().isoformat(), last_error=None)
    except HHError as e:
        await _save(db, last_poll=now().isoformat(), last_error=str(e)[:300])
        return {"added": added, "error": str(e)}
    return {"added": added, "seen": seen}


# ---------- the funnel answers back ----------
async def answer(db: AsyncSession, c: Candidate, kind: str) -> str | None:
    """kind invite|discard: the matching action of the response on hh.kz. Returns an error text or None (also when off)."""
    v = await state(db)
    if not c.hh_negotiation_id or not v.get("refresh"):
        return None
    cfg = answer_cfg(v)
    if not cfg["invite" if kind == "invite" else "reject"]:
        return None
    message = cfg["invite_text" if kind == "invite" else "reject_text"]
    try:
        n = await _get(db, f"/negotiations/{c.hh_negotiation_id}")
        want = INVITE if kind == "invite" else DISCARD
        acts = {a.get("id"): a for a in n.get("actions") or [] if isinstance(a, dict)}
        act = next((acts[a] for a in want if a in acts), None)
        if act is None:
            return "на hh.kz это действие сейчас недоступно"
        url = act.get("url") or f"{API}/negotiations/{act['id']}/{c.hh_negotiation_id}"
        data = {"message": message[:2000]} if message and act.get("message_required") is not False else {}
        r = await _http(act.get("method") or "PUT", url, token=await access(db), data=data, params={"host": HOST})
        if r.status_code >= 300:
            return f"hh.kz ответил {r.status_code}"
    except HHError as e:
        return str(e)[:200]
    return None
