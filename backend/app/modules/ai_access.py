"""«Доступ для Claude» (owner, 07.12.2026): the owner's own AI assistant reads the programme.

The owner makes a key in the settings and adds its address to his assistant as a connector (MCP over HTTP).
The assistant then asks for data with two tools: the list of what can be read, and one reading. Owner, 22.12.2026: every page can be read, and a fixed list of
changes (EDITS: tasks, staff training, plans, content plan, bot) goes through school_edit. A reading is an
ordinary GET of this API made in the owner's name, so it shows what the owner sees: only GET, only the sections
listed below, and the database session of such a request is read only. Owner, 17.12.2026: two changes only, a task
and a review typed in, each through its own fixed API call (WRITES), never a general POST.
Every reading is written to the audit log. The key is kept as a hash; ending its session or «Отключить» closes it.
"""
import json
import re
import secrets
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.db import READ_ONLY
from app.core.deps import DB, CurrentActor, ensure_staff_mfa
from app.core.errors import bad_request, forbidden, not_found
from app.core.ratelimit import client_ip, hit
from app.core.schemas import In
from app.core.security import create_access_token, sha256
from app.models import AiKey, AuthSession, User

router = APIRouter(tags=["ai-access"])

MAX_KEYS = 3
KEY_YEARS = 5
MAX_TEXT = 60_000
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

# What the assistant may read: the first part of the path after /api.
SECTIONS = {
    "about", "ads", "audit", "books", "branches", "checkins", "coins", "complaints", "crm", "daily-report",
    "daily-reports", "dashboard", "debtors", "expense-categories", "expenses", "finance", "forms", "form-responses", "groups",
    "homework", "content-plan", "gis-reviews", "lesson-surveys", "lessons", "levels", "news", "packages", "payments", "payroll", "plans", "profiles", "rates",
    "reports", "roles", "search", "shop", "staff", "staff-directory", "students", "tasks", "test-sessions", "training",
    # owner, 22.12.2026: «все страницы»
    "analytics", "attempts", "bot", "branch-dashboard", "calls", "certificates", "contracts", "diagnostics", "inbox", "leads",
    "library", "methodist", "pipelines", "quizzes", "references", "sales-dashboard", "smm", "sources", "teacher-dashboard",
    "tests", "user-docs", "vocab",
}
# Never: files and pictures, Excel, QR codes, videos of answers, and anything that is not plain data.
DENIED = re.compile(r"(\.xlsx$|/export|/qr$|/video|/content$|/template|/files?(/|$)|/stage-access$|/trial-slots$|/move-options$|^/(?!training/)[^?]*/review$|/pdf$|/scan$|/contract$)")  # the key of a staff test stays closed too
# Owner, 28.12.2026: the connector may fetch a call's recording (/crm/calls/record?call_id=…), as the owner may listen.
AUDIO_PATHS = {"/crm/calls/record"}
MAX_AUDIO = 12 * 1024 * 1024
SAFE_PATH = re.compile(r"^/[A-Za-z0-9_\-/.]{1,200}$")

INSTRUCTIONS = (
    "One English — школа английского языка в Шымкенте (филиалы «Янги шахар» и «Север»). Это подключение даёт "
    "чтение данных программы школы от имени владельца: ученики, группы, расписание и посещаемость, оплаты, финансы, "
    "зарплата, лиды CRM, задачи, отчёты, контент-план (/content-plan/items с датами date_from, date_to и статусом), запись звонка (/crm/calls/record с call_id из /crm/calls). "
    "Изменять можно задачи, обучение сотрудников, планы, контент-план, настройки бота и отзывы (school_edit, а также "
    "school_create_task и school_create_review); остальное только чтение, удалений нет. Перед созданием задачи найдите id сотрудников в /staff. Сначала вызовите school_sections, чтобы увидеть "
    "список разделов и их параметры, затем school_read с нужным путём. Суммы в тенге (₸), время школы UTC+5, даты в "
    "параметрах в виде ГГГГ-ММ-ДД. Большие списки сужайте фильтрами и поиском. Данные личные: не публикуйте их."
)


def allowed(path: str) -> bool:
    if not SAFE_PATH.match(path) or ".." in path or "//" in path:
        return False
    return path.strip("/").split("/")[0] in SECTIONS and not DENIED.search(path)


_catalog: dict[int, str] = {}


def catalog(app) -> str:
    """The readable sections with what they take, from the API's own description."""
    if id(app) in _catalog:
        return _catalog[id(app)]
    lines = []
    for path, ops in sorted(app.openapi()["paths"].items()):
        op = ops.get("get")
        short = path.removeprefix("/api")
        if op is None or not allowed(re.sub(r"\{[^}]+\}", "1", short)):
            continue
        params = [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"]
        about = (op.get("description") or op.get("summary") or "").strip().split("\n")[0][:160]
        lines.append(f"{short}" + (f" ?{','.join(params)}" if params else "") + (f" — {about}" if about else ""))
    _catalog[id(app)] = "\n".join(lines)
    return _catalog[id(app)]


TOOLS = [
    {
        "name": "school_sections",
        "title": "Разделы программы One English",
        "description": "Список того, что можно прочитать из программы школы: путь раздела, его параметры (после «?») "
                       "и короткое описание. Вызывайте первым, чтобы выбрать путь для school_read.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "school_read",
        "title": "Прочитать данные One English",
        "description": "Читает один раздел программы школы и возвращает данные в JSON. path — путь из school_sections, "
                       "например /dashboard/day, /students, /students/15, /payments, /crm/board, /reports/teachers. "
                       "params — параметры раздела, например {\"date\": \"2026-12-07\"} или {\"q\": \"Айша\"}. "
                       "Только чтение.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь раздела, начинается с /"},
                "params": {"type": "object", "description": "Параметры раздела", "additionalProperties": True},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "school_create_task",
        "title": "Создать задачу в One English",
        "description": "Создаёт задачу сотрудникам от имени владельца. assignee_ids — id сотрудников из /staff. due_at — срок "
                       "в виде ГГГГ-ММ-ДДTЧЧ:ММ (время школы). link_type student|lead|group|lesson и link_id — к чему задача.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 2, "maxLength": 255},
                "description": {"type": "string", "maxLength": 8000},
                "assignee_ids": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 50},
                "due_at": {"type": "string"},
                "priority": {"type": "string", "enum": ["low", "normal", "high"]},
                "branch_id": {"type": "integer"},
                "link_type": {"type": "string", "enum": ["student", "lead", "group", "lesson"]},
                "link_id": {"type": "integer"},
            },
            "required": ["title", "assignee_ids"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "school_create_review",
        "title": "Добавить отзыв в One English",
        "description": "Добавляет отзыв о школе (как «Добавить отзыв» в Задачи → Отзывы): branch_id филиала из /branches, "
                       "author, rating 1–5, body текст, posted_on дата отзыва ГГГГ-ММ-ДД. Тот же отзыв дважды не добавляется.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "branch_id": {"type": "integer"},
                "author": {"type": "string", "maxLength": 255},
                "rating": {"type": "integer", "minimum": 1, "maximum": 5},
                "body": {"type": "string", "maxLength": 20000},
                "posted_on": {"type": "string"},
            },
            "required": ["branch_id", "rating", "posted_on"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "school_edit",
        "title": "Изменить данные One English",
        "description": "Меняет данные программы от имени владельца тем же запросом, что и кнопка на сайте. Можно только: "
                       "задачи (POST /tasks, PATCH /tasks/{id} — статус, описание, исполнители, срок; POST /tasks/{id}/comments), "
                       "обучение сотрудников (POST /training/courses, POST /training/courses/{id}/materials, POST /training/tests, "
                       "PUT /training/tests/{id}, PUT /training/test-attempts/{id}/review, POST /training/test-attempts/{id}/retake), "
                       "планы (PATCH /plans/week, PUT /plans/norm), контент-план (PATCH /content-plan/items/{id}), бот (PUT /bot — "
                       "весь объект config из GET /bot; POST /bot/test — проверка ответа), отзывы (POST /gis-reviews), "
                       "креативы рекламы (POST /ads/creatives: week ГГГГ-ММ-ДД, num, audience, hook, text_ru, text_kk, banner_url, "
                       "story_url, branch_id; только после «да» директора, статус всегда «На одобрении», одобрить нельзя). "
                       "Перед изменением прочитайте запись через school_read и отправьте полные поля. Удаления нет.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "method": {"type": "string", "enum": ["POST", "PATCH", "PUT"]},
                "path": {"type": "string"},
                "body": {"type": "object", "additionalProperties": True},
            },
            "required": ["method", "path", "body"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
]
# Owner, 22.12.2026: Claude also edits tasks, staff training, plans, the content plan and the bot. Only these calls,
# each the same API call as the button on the site (same checks and rights), never a delete.
EDITS = [
    ("POST", r"/tasks"), ("PATCH", r"/tasks/\d+"), ("POST", r"/tasks/\d+/comments"),
    ("POST", r"/training/courses"), ("POST", r"/training/courses/\d+/materials"), ("POST", r"/training/tests"),
    ("PUT", r"/training/tests/\d+"), ("PUT", r"/training/test-attempts/\d+/review"), ("POST", r"/training/test-attempts/\d+/retake"),
    ("PATCH", r"/plans/week"), ("PUT", r"/plans/norm"),
    ("PATCH", r"/content-plan/items/\d+"),
    ("PUT", r"/bot"), ("POST", r"/bot/test"),
    ("POST", r"/gis-reviews"),
    ("POST", r"/ads/creatives"),  # owner 26.12.2026: Thursday's creatives, always «На одобрении», after the director's «да»
]


def editable(method: str, path: str) -> bool:
    return bool(SAFE_PATH.match(path)) and any(m == method and re.fullmatch(rx, path) for m, rx in EDITS)


# The first two fixed changes (owner, 17.12.2026): tool → the one API call it makes, and its fields.
WRITES = {
    "school_create_task": ("/tasks", ("title", "description", "assignee_ids", "due_at", "priority", "branch_id", "link_type", "link_id")),
    "school_create_review": ("/gis-reviews", ("branch_id", "author", "rating", "body", "posted_on")),
}


# ---------- the keys (the owner's settings) ----------
def _owner(actor) -> None:
    ensure_staff_mfa(actor)
    if not actor.is_staff or not actor.is_owner:
        raise forbidden()


def _live(k: AiKey, sess: AuthSession | None, t: datetime) -> bool:
    return k.revoked_at is None and sess is not None and sess.is_live(t)


@router.get("/ai-access")
async def keys(db: DB, actor: CurrentActor) -> dict:
    _owner(actor)
    t = datetime.now(UTC)
    rows = (await db.execute(select(AiKey, AuthSession).outerjoin(AuthSession, AuthSession.id == AiKey.session_id)
                             .where(AiKey.user_id == actor.id).order_by(AiKey.id.desc()).limit(20))).all()
    return {"max": MAX_KEYS,
            "items": [{"id": k.id, "name": k.name, "created_at": k.created_at, "last_used_at": k.last_used_at,
                       "calls": k.calls, "active": _live(k, s, t)} for k, s in rows]}


class KeyIn(In):
    name: str = Field(default="Claude", min_length=1, max_length=100)


@router.post("/ai-access", status_code=201)
async def make_key(body: KeyIn, db: DB, actor: CurrentActor) -> dict:
    """A new key. Its address is given once, here; later only «Отключить» is possible."""
    _owner(actor)
    t = datetime.now(UTC)
    rows = (await db.execute(select(AiKey, AuthSession).outerjoin(AuthSession, AuthSession.id == AiKey.session_id)
                             .where(AiKey.user_id == actor.id, AiKey.revoked_at.is_(None)))).all()
    if sum(1 for k, s in rows if _live(k, s, t)) >= MAX_KEYS:
        raise bad_request(f"Уже есть {MAX_KEYS} действующих ключа: отключите лишний")
    key = secrets.token_urlsafe(32)
    # its own session, which nobody can refresh: the refresh hash is of a value that is thrown away
    sess = AuthSession(user_id=actor.id, refresh_hash=sha256(secrets.token_urlsafe(48)), user_agent=f"Доступ для Claude: {body.name}"[:255],
                       ip=actor.ip, mfa_passed=True, created_at=t, last_used_at=t, expires_at=t + timedelta(days=365 * KEY_YEARS))
    db.add(sess)
    await db.flush()
    k = AiKey(user_id=actor.id, session_id=sess.id, name=body.name.strip(), key_hash=sha256(key), created_at=t)
    db.add(k)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="ai.key_create", entity="ai_key", entity_id=k.id, ip=actor.ip, after={"name": k.name})
    await db.commit()
    return {"id": k.id, "name": k.name, "path": f"/api/mcp/{key}"}


@router.delete("/ai-access/{key_id}", status_code=204)
async def revoke_key(key_id: int, db: DB, actor: CurrentActor) -> None:
    _owner(actor)
    k = await db.get(AiKey, key_id)
    if k is None or k.user_id != actor.id:
        raise not_found()
    t = datetime.now(UTC)
    k.revoked_at = k.revoked_at or t
    sess = await db.get(AuthSession, k.session_id)
    if sess is not None and sess.revoked_at is None:
        sess.revoked_at, sess.revoke_reason = t, "ai_key_revoked"
    await write_audit(db, actor_id=actor.id, action="ai.key_revoke", entity="ai_key", entity_id=k.id, ip=actor.ip)
    await db.commit()


# ---------- the connector (MCP, streamable HTTP, answers as plain JSON) ----------
def _result(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _error(rid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _text(text: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": error}


async def _read(request: Request, db: DB, k: AiKey, sess: AuthSession, args: dict) -> dict:
    path = str(args.get("path") or "").split("?")[0].strip()
    path = "/" + path.strip("/").removeprefix("api/") if path else ""
    if not allowed(path):
        return _text("Этот раздел недоступен для чтения. Список разделов: school_sections.", True)
    params = args.get("params") or {}
    if not isinstance(params, dict) or len(params) > 30:
        return _text("params должен быть объектом с параметрами раздела.", True)
    query = {str(a)[:60]: ("true" if b is True else "false" if b is False else str(b)[:300])
             for a, b in params.items() if b is not None and not isinstance(b, (dict, list))}
    token = create_access_token(k.user_id, sess.id, True)
    mark = READ_ONLY.set(True)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://ai.internal") as c:
            r = await c.get(f"/api{path}", params=query, headers={"Authorization": f"Bearer {token}", "X-Real-IP": client_ip(request)})
    finally:
        READ_ONLY.reset(mark)
    await write_audit(db, actor_id=k.user_id, action="ai.read", entity="ai_key", entity_id=k.id, ip=client_ip(request),
                      note=(path + ("?" + "&".join(sorted(query)) if query else ""))[:250], after={"status": r.status_code})
    kind = r.headers.get("content-type", "")
    if path in AUDIO_PATHS and r.status_code == 200 and kind.startswith("audio/"):
        if len(r.content) > MAX_AUDIO:
            return _text("Запись слишком большая для передачи (больше 12 МБ).", True)
        import base64
        return {"content": [{"type": "audio", "data": base64.b64encode(r.content).decode(), "mimeType": kind.split(";")[0]}], "isError": False}
    if "json" not in kind:
        return _text("Этот раздел отдаёт не данные, а файл: прочитать его нельзя.", True)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except Exception:
            detail = None
        return _text(f"Ошибка {r.status_code}: {detail if isinstance(detail, str) else 'проверьте путь и параметры (school_sections)'}", True)
    text = json.dumps(r.json(), ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n… [ответ обрезан: он слишком большой. Сузьте запрос фильтрами, датами или поиском]"
    return _text(text)


async def _write(request: Request, db: DB, k: AiKey, sess: AuthSession, name: str, args: dict) -> dict:
    """One of the two allowed changes, made through the same API call as the button on the site (same checks, same
    rights, its own audit line), plus an «ai.write» line. Nothing else is ever posted."""
    path, fields = WRITES[name]
    body = {f: args[f] for f in fields if args.get(f) is not None}
    if name == "school_create_task" and isinstance(body.get("due_at"), str) and len(body["due_at"]) <= 16:
        body["due_at"] = body["due_at"] + ("T18:00" if len(body["due_at"]) == 10 else "") + ":00+05:00"
    token = create_access_token(k.user_id, sess.id, True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://ai.internal") as c:
        r = await c.post(f"/api{path}", json=body, headers={"Authorization": f"Bearer {token}", "X-Real-IP": client_ip(request)})
    await write_audit(db, actor_id=k.user_id, action="ai.write", entity="ai_key", entity_id=k.id, ip=client_ip(request),
                      note=name, after={"status": r.status_code})
    try:
        data = r.json()
    except ValueError:
        data = None
    if r.status_code >= 400:
        detail = data.get("detail") if isinstance(data, dict) else None
        return _text(f"Ошибка {r.status_code}: {detail if isinstance(detail, str) else 'проверьте поля'}", True)
    return _text(("Задача создана: " if name == "school_create_task" else "Отзыв добавлен: ")
                 + json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)[:4000])


async def _edit(request: Request, db: DB, k: AiKey, sess: AuthSession, args: dict) -> dict:
    method = str(args.get("method") or "").upper()
    path = "/" + str(args.get("path") or "").split("?")[0].strip().strip("/").removeprefix("api/")
    body = args.get("body")
    if not editable(method, path) or not isinstance(body, dict):
        return _text("Это изменение недоступно. Что можно менять — в описании school_edit.", True)
    if len(json.dumps(body, ensure_ascii=False, default=str)) > MAX_TEXT:
        return _text("Слишком большое изменение.", True)
    token = create_access_token(k.user_id, sess.id, True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://ai.internal") as c:
        r = await c.request(method, f"/api{path}", json=body, headers={"Authorization": f"Bearer {token}", "X-Real-IP": client_ip(request)})
    await write_audit(db, actor_id=k.user_id, action="ai.write", entity="ai_key", entity_id=k.id, ip=client_ip(request),
                      note=f"через Claude: {method} {path}"[:250], after={"status": r.status_code})
    try:
        data = r.json()
    except ValueError:
        data = None
    if r.status_code >= 400:
        detail = data.get("detail") if isinstance(data, dict) else None
        return _text(f"Ошибка {r.status_code}: {detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)[:1500] if detail else 'проверьте поля'}", True)
    return _text("Готово: " + json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)[:8000])


async def _handle(request: Request, db: DB, k: AiKey, sess: AuthSession, msg) -> dict | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request")
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:
        return None  # a notification: nothing to answer
    if method == "initialize":
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        return _result(rid, {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": {"name": "one-english", "title": "One English", "version": "1.0.0"},
                             "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(rid, {})
    if method == "tools/list":
        return _result(rid, {"tools": TOOLS})
    if method in ("resources/list", "prompts/list"):
        return _result(rid, {method.split("/")[0]: []})
    if method == "tools/call":
        name, args = (params.get("name"), params.get("arguments") or {}) if isinstance(params, dict) else (None, {})
        if name == "school_sections":
            return _result(rid, _text(catalog(request.app)))
        if name == "school_read" and isinstance(args, dict):
            return _result(rid, await _read(request, db, k, sess, args))
        if name == "school_edit" and isinstance(args, dict):
            return _result(rid, await _edit(request, db, k, sess, args))
        if name in WRITES and isinstance(args, dict):
            return _result(rid, await _write(request, db, k, sess, name, args))
        return _error(rid, -32602, "Unknown tool")
    return _error(rid, -32601, "Method not found")


@router.post("/mcp/{key}", include_in_schema=False)
async def mcp(key: str, request: Request, db: DB) -> Response:
    await hit(f"mcp-ip:{client_ip(request)}", 300, 60)
    k = await db.scalar(select(AiKey).where(AiKey.key_hash == sha256(key))) if 20 <= len(key) <= 100 else None
    sess = await db.get(AuthSession, k.session_id) if k is not None else None
    user = await db.get(User, k.user_id) if k is not None else None
    if k is None or not _live(k, sess, datetime.now(UTC)) or user is None or not user.is_active or user.archived_at is not None:
        return JSONResponse({"detail": "Ключ не действует"}, status_code=404)
    await hit(f"mcp-key:{k.id}", 120, 60)
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse(_error(None, -32700, "Parse error"), status_code=400)
    many = isinstance(body, list)
    if many and not 0 < len(body) <= 20:
        return JSONResponse(_error(None, -32600, "Invalid request"), status_code=400)
    answers = [a for a in [await _handle(request, db, k, sess, m) for m in (body if many else [body])] if a is not None]
    t = datetime.now(UTC)
    k.last_used_at, k.calls, sess.last_used_at = t, k.calls + 1, t
    await db.commit()
    if not answers:
        return Response(status_code=202)
    return JSONResponse(answers if many else answers[0])


@router.get("/mcp/{key}", include_in_schema=False)
@router.delete("/mcp/{key}", include_in_schema=False)
async def mcp_no_stream(key: str) -> Response:
    """No server-to-client stream and no sessions here: every answer comes back on the POST."""
    return Response(status_code=405, headers={"Allow": "POST"})
