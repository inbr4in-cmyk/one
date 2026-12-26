"""«Диагностика» (owner, 18.12.2026): the placement test for a new client and again after a finished level.

The two tests (kids, adults) are the school's own pages, uploaded by the methodist or the owner into storage — never in
the code (the repository is public). A staff member with diag.send gives a one-time link from the lead card or the
student card; the client takes the test on that link, the page's own result (overall percent, the level it suggests,
sections, topics to work on) is saved. A lead's results move to the student card by themselves (lead → student), a
retake after a level shows the difference with the previous one.

The page runs in a sandboxed frame without our origin: it talks to the platform only through postMessage, and the
platform keeps the result. Students have no button: the link is given by the staff.
"""
import json
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Body, File, Request, UploadFile
from pydantic import Field
from sqlalchemy import or_, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.ratelimit import client_ip, hit
from app.core.schemas import In
from app.models import Diagnostic, Lead, Student
from app.modules.crm.service import get_lead_scoped
from app.modules.students.scope import get_student_scoped
from app.services.clock import local, now

router = APIRouter(tags=["diagnostics"])
KINDS = {"kids": "Детский", "adults": "Взрослый"}
HOOKS = ('location.hash==="#student"', "const SP=new URLSearchParams(location.search);")
MAX_HTML = 2_000_000
MAX_RECORD = 400_000


def _dir() -> Path:
    d = Path(get_settings().storage_dir) / "diagnostics"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _levels(html: str) -> list[dict]:
    """The page's own level list: const C=[{n:"…",c:"…",…}, …]."""
    m = re.search(r"const C=\[(.*?)\];", html, re.S)
    if not m:
        return []
    return [{"name": n, "code": c} for n, c in re.findall(r'\{n:"([^"]+)",c:"([^"]*)"', m.group(1))]


def _template(kind: str) -> tuple[str, list[dict]] | None:
    f = _dir() / f"{kind}.html"
    if not f.exists():
        return None
    html = f.read_text("utf-8")
    return html, _levels(html)


def _page(html: str, boot: dict) -> str:
    """The school's page with a small bridge: student mode, no address bar, results go to the platform."""
    for h in HOOKS:
        html = html.replace(h, {HOOKS[0]: "window.__OE_STUDENT", HOOKS[1]: 'const SP=new URLSearchParams(window.__OE_QS||"");'}[h], 1)
    data = json.dumps(boot, ensure_ascii=False).replace("</", "<\\/")
    shim = (
        "<script>(function(){var B=" + data + ";window.__OE_STUDENT=!!B.student;window.__OE_QS=B.qs||'';"
        "function post(t,d){try{parent.postMessage({oe:t,d:d},'*')}catch(e){}}"
        "var db={doc:function(){return{set:function(r){post('result',r);return Promise.resolve()},"
        "delete:function(){return Promise.resolve()}}},collection:function(){return{onSnapshot:function(cb){"
        "setTimeout(function(){cb({metadata:{},docs:(B.others||[]).map(function(r){return{data:function(){return r}}})})},0);"
        "return function(){}}}}};"
        "window.claude={use:function(n){return Promise.resolve(n==='db'?db:null)},hot:{data:B.record?B.record.data:{},snapshot:function(){}}};"
        "})();</script>"
    )
    i = html.find("<head>")
    return html[: i + 6] + shim + html[i + 6:] if i >= 0 else shim + html


def _num(v, lo=0, hi=100) -> int | None:
    return int(v) if isinstance(v, (int, float)) and lo <= v <= hi else None


def _apply(d: Diagnostic, r: dict, levels: list[dict]) -> None:
    if not isinstance(r, dict) or len(json.dumps(r, ensure_ascii=False)) > MAX_RECORD:
        raise bad_request("Результат слишком большой")
    d.record = r
    d.score = _num(r.get("all"))
    d.level_idx = _num(r.get("ci"), 0, max(len(levels) - 1, 0)) if levels else None
    lv = levels[d.level_idx] if d.level_idx is not None and levels else None
    d.level_name, d.level_code = (lv["name"], lv["code"]) if lv else (None, None)
    pct = r.get("pct") if isinstance(r.get("pct"), dict) else {}
    d.parts = {str(k)[:4]: _num(v) for k, v in list(pct.items())[:10]}
    d.topics = [str(t)[:120] for t in (r.get("topics") or [])[:40] if isinstance(t, str)]
    if d.status != "done":
        d.status, d.done_at = "done", now()


SECTIONS = {
    "kids": {"v": "Слова", "l": "Слушаю", "r": "Читаю", "g": "Грамматика"},
    "adults": {"g": "Грамматика", "v": "Лексика", "r": "Чтение", "l": "Аудирование", "w": "Письмо", "s": "Говорение"},
}


def _out(d: Diagnostic, prev: Diagnostic | None = None) -> dict:
    names = SECTIONS.get(d.kind, {})
    o = {"id": d.id, "kind": d.kind, "kind_name": KINDS.get(d.kind, d.kind), "status": d.status, "lead_id": d.lead_id,
         "student_id": d.student_id, "name": d.name, "created_at": d.created_at, "done_at": d.done_at, "score": d.score,
         "level_name": d.level_name, "level_code": d.level_code, "token": d.token if d.status == "sent" else None,
         "parts": [{"key": k, "name": names.get(k, k), "value": v} for k, v in (d.parts or {}).items() if v is not None],
         "topics": d.topics or [], "pending": bool((d.record or {}).get("pending")), "diff": None}
    if prev is not None and d.status == "done" and prev.score is not None and d.score is not None:
        pp = prev.parts or {}
        o["diff"] = {"from_id": prev.id, "from_date": prev.done_at, "score": d.score - prev.score,
                     "from_level": prev.level_name, "level_up": (d.level_idx or 0) - (prev.level_idx or 0),
                     "parts": [{"key": k, "name": names.get(k, k), "value": v - pp[k]} for k, v in (d.parts or {}).items()
                               if v is not None and pp.get(k) is not None]}
    return o


def _with_diff(rows: list[Diagnostic]) -> list[dict]:
    """Newest first; each finished test against the previous finished one of the same kind."""
    done = sorted([r for r in rows if r.status == "done"], key=lambda r: (r.done_at or r.created_at, r.id))
    prev: dict[int, Diagnostic] = {}
    last: dict[str, Diagnostic] = {}
    for r in done:
        if r.kind in last:
            prev[r.id] = last[r.kind]
        last[r.kind] = r
    return [_out(r, prev.get(r.id)) for r in sorted(rows, key=lambda r: (r.created_at, r.id), reverse=True) if r.status != "cancelled"]


async def _of_student(db: DB, s: Student) -> list[Diagnostic]:
    leads = select(Lead.id).where(Lead.student_id == s.id)
    conds = [Diagnostic.student_id == s.id, Diagnostic.lead_id.in_(leads)]
    if s.lead_id:
        conds.append(Diagnostic.lead_id == s.lead_id)
    return list(await db.scalars(select(Diagnostic).where(or_(*conds))))


class SendIn(In):
    kind: str = Field(pattern="^(kids|adults)$")


def _new(kind: str, actor: Actor, **kw) -> Diagnostic:
    if _template(kind) is None:
        raise bad_request(f"Тест «{KINDS[kind]}» ещё не загружен: Тесты → Диагностика")
    return Diagnostic(kind=kind, token=secrets.token_urlsafe(18), created_by=actor.id, status="sent", **kw)


def _link(d: Diagnostic) -> dict:
    return {"id": d.id, "token": d.token, "path": f"/diag/{d.token}"}


@router.post("/crm/leads/{lead_id}/diagnostics", status_code=201)
async def send_to_lead(lead_id: int, body: SendIn, db: DB, actor: Actor = require("diag", "send")) -> dict:
    lead = await get_lead_scoped(db, actor, lead_id, "view")
    if lead.student_id:
        s = await db.get(Student, lead.student_id)
        d = _new(body.kind, actor, student_id=s.id, branch_id=s.branch_id, name=s.full_name, phone=s.phone)
    else:
        d = _new(body.kind, actor, lead_id=lead.id, branch_id=lead.branch_id, name=lead.full_name, phone=lead.phone or lead.parent_phone)
    db.add(d)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="diag.send", entity="lead", entity_id=lead.id, branch_id=lead.branch_id,
                      ip=actor.ip, after={"diagnostic": d.id, "kind": d.kind})
    await db.commit()
    return _link(d)


@router.post("/students/{student_id}/diagnostics", status_code=201)
async def send_to_student(student_id: int, body: SendIn, db: DB, actor: Actor = require("diag", "send")) -> dict:
    """«Повторная диагностика» after a level, or the first one for a student who came without a lead."""
    s = await get_student_scoped(db, actor, student_id, "diag", "send")
    d = _new(body.kind, actor, student_id=s.id, branch_id=s.branch_id, name=s.full_name, phone=s.phone)
    db.add(d)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="diag.send", entity="student", entity_id=s.id, branch_id=s.branch_id,
                      ip=actor.ip, after={"diagnostic": d.id, "kind": d.kind})
    await db.commit()
    return _link(d)


@router.get("/crm/leads/{lead_id}/diagnostics")
async def lead_list(lead_id: int, db: DB, actor: Actor = require("diag", "view")) -> list[dict]:
    lead = await get_lead_scoped(db, actor, lead_id, "view")
    if lead.student_id:
        s = await db.get(Student, lead.student_id)
        return _with_diff(await _of_student(db, s))
    return _with_diff(list(await db.scalars(select(Diagnostic).where(Diagnostic.lead_id == lead.id))))


@router.get("/students/{student_id}/diagnostics")
async def student_list(student_id: int, db: DB, actor: Actor = require("diag", "view")) -> list[dict]:
    s = await get_student_scoped(db, actor, student_id, "diag", "view")
    return _with_diff(await _of_student(db, s))


async def _mine(db: DB, actor: Actor, diag_id: int, action: str) -> Diagnostic:
    d = await db.get(Diagnostic, diag_id)
    if d is None:
        raise not_found("Диагностика")
    if d.student_id:
        await get_student_scoped(db, actor, d.student_id, "diag", action)
    elif d.lead_id:
        await get_lead_scoped(db, actor, d.lead_id, "view")
    else:
        raise not_found("Диагностика")
    return d


async def _family(db: DB, d: Diagnostic) -> list[Diagnostic]:
    if d.student_id:
        s = await db.get(Student, d.student_id)
        rows = await _of_student(db, s)
    else:
        rows = list(await db.scalars(select(Diagnostic).where(Diagnostic.lead_id == d.lead_id)))
    return [r for r in rows if r.kind == d.kind and r.status == "done" and r.record]


@router.get("/diagnostics/{diag_id}/report")
async def report(diag_id: int, db: DB, actor: Actor = require("diag", "view")) -> dict:
    """The page in the teacher's mode with this result open (and the earlier ones of the person to compare)."""
    d = await _mine(db, actor, diag_id, "view")
    if d.status != "done" or not d.record:
        raise bad_request("Тест ещё не сдан")
    tpl = _template(d.kind)
    if tpl is None:
        raise bad_request("Шаблон теста не загружен")
    others = [r.record for r in await _family(db, d)]
    return {"html": _page(tpl[0], {"student": False, "record": d.record, "others": others}), "can_edit": actor.can("diag", "send")}


@router.put("/diagnostics/{diag_id}/record")
async def save_record(diag_id: int, db: DB, record: dict = Body(...), actor: Actor = require("diag", "send")) -> dict:
    """The teacher completes Writing / Speaking (adults) or changes the plan on the report: the page saves again.
    A record the page started anew in the teacher's mode becomes a new result of the same person (test in the office)."""
    d = await _mine(db, actor, diag_id, "send")
    tpl = _template(d.kind)
    levels = tpl[1] if tpl else []
    rid = record.get("id") if isinstance(record, dict) else None
    target = next((r for r in await _family(db, d) if (r.record or {}).get("id") == rid), None)
    if target is None:
        target = Diagnostic(kind=d.kind, token=secrets.token_urlsafe(18), created_by=actor.id, lead_id=d.lead_id,
                            student_id=d.student_id, branch_id=d.branch_id, name=d.name, phone=d.phone, status="sent")
        db.add(target)
    _apply(target, record, levels)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="diag.record", entity="diagnostic", entity_id=target.id,
                      branch_id=target.branch_id, ip=actor.ip, after={"score": target.score, "level": target.level_name})
    await db.commit()
    return {"id": target.id}


@router.post("/diagnostics/{diag_id}/cancel", status_code=204)
async def cancel(diag_id: int, db: DB, actor: Actor = require("diag", "send")) -> None:
    d = await _mine(db, actor, diag_id, "send")
    if d.status != "sent":
        raise conflict("Тест уже сдан")
    d.status = "cancelled"
    await write_audit(db, actor_id=actor.id, action="diag.cancel", entity="diagnostic", entity_id=d.id, branch_id=d.branch_id, ip=actor.ip)
    await db.commit()


# ---------- the client's link ----------

@router.get("/public/diag/{token}")
async def open_link(token: str, request: Request, db: DB) -> dict:
    await hit(f"diag:{client_ip(request)}", 300, 3600)
    d = await db.scalar(select(Diagnostic).where(Diagnostic.token == token))
    if d is None or d.status == "cancelled":
        raise not_found("Ссылка")
    if d.status == "done":
        return {"status": "done", "html": None}
    tpl = _template(d.kind)
    if tpl is None:
        raise not_found("Ссылка")
    from urllib.parse import urlencode

    qs = urlencode({"name": (d.name or "")[:80], "phone": (d.phone or "")[:20]})  # the page asks for them otherwise
    return {"status": "sent", "html": _page(tpl[0], {"student": True, "qs": qs})}


@router.post("/public/diag/{token}/result")
async def link_result(token: str, request: Request, db: DB, record: dict = Body(...)) -> dict:
    await hit(f"diag-save:{client_ip(request)}", 60, 3600)
    d = await db.scalar(select(Diagnostic).where(Diagnostic.token == token).with_for_update())
    if d is None or d.status == "cancelled":
        raise not_found("Ссылка")
    if d.status == "done":
        return {"ok": True}
    tpl = _template(d.kind)
    _apply(d, record, tpl[1] if tpl else [])
    await write_audit(db, actor_id=None, action="diag.done", entity="diagnostic", entity_id=d.id, branch_id=d.branch_id,
                      after={"score": d.score, "level": d.level_name})
    await db.commit()
    return {"ok": True}


# ---------- the two tests ----------

@router.get("/diagnostics/templates")
async def templates(actor: Actor = require("diag", "view")) -> list[dict]:
    out = []
    for k, n in KINDS.items():
        f = _dir() / f"{k}.html"
        tpl = _template(k)
        out.append({"kind": k, "name": n, "loaded": tpl is not None, "levels": tpl[1] if tpl else [],
                    "updated_at": local(datetime.fromtimestamp(f.stat().st_mtime, tz=UTC)) if tpl else None})
    return out


@router.post("/diagnostics/templates/{kind}")
async def upload_template(kind: str, db: DB, file: UploadFile = File(...), actor: Actor = require("tests", "edit")) -> dict:
    if kind not in KINDS:
        raise not_found("Тест")
    if not (actor.is_owner or actor.can("diag", "send")):
        raise forbidden()
    raw = await file.read(MAX_HTML + 1)
    if len(raw) > MAX_HTML:
        raise bad_request("Файл больше 2 МБ")
    try:
        html = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise bad_request("Нужен файл .html в кодировке UTF-8") from None
    if any(h not in html for h in HOOKS) or "window.claude" not in html:
        raise bad_request("Этот файл не похож на тест на уровень One English")
    levels = _levels(html)
    if not levels:
        raise bad_request("В тесте не найден список уровней")
    (_dir() / f"{kind}.html").write_text(html, "utf-8")
    await write_audit(db, actor_id=actor.id, action="diag.template", entity="diagnostic", entity_id=None, ip=actor.ip,
                      after={"kind": kind, "levels": [x["name"] for x in levels], "size": len(raw)})
    await db.commit()
    return {"kind": kind, "levels": levels}
