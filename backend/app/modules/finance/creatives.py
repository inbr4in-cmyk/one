"""«Креативы» in «Реклама» (owner's ТЗ 26.12.2026): the library, the director's approval, ads ↔ creatives, «Итоги по
креативам» with hints and the targetologist's decisions, signals, settings.

Director (owner): everything, approves and rejects, the settings. Targetologist: creates and edits creatives, ties ads,
decides on the week's results. Others who open «Реклама»: view only. The owner's Claude (connector) may only create a
creative, always «На одобрении»."""
from datetime import date, timedelta

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.schemas import In
from app.models import AdCreative, AdCreativeAd, AdCreativeDecision, Branch, User
from app.modules.finance.ad_report import _xlsx, is_target, period, rate_now, scope
from app.modules.finance.ads import _ads
from app.services import ad_report as rep
from app.services import creatives as cr
from app.services import files
from app.services.clock import now, today

router = APIRouter(tags=["ads"])
FIELDS = ("week", "num", "branch_id", "audience", "hook", "text_ru", "text_kk", "banner_url", "story_url", "old_code")
CONTENT = ("hook", "text_ru", "text_kk", "banner_url", "story_url", "banner_key", "story_key", "audience", "branch_id")
STATUS_RU = {"draft": "Черновик", "review": "На одобрении", "approved": "Одобрено", "rejected": "Отклонено"}
DECISION_RU = {"extend": "Продлить", "off": "Отключить", "banner": "Заменить баннер", "few": "Мало данных"}


def can_edit(actor: Actor) -> bool:
    return actor.is_owner or is_target(actor)


def editor(actor: Actor) -> None:
    if not can_edit(actor):
        raise forbidden("Креативы ведут директор и таргетолог")


def via_ai(request: Request) -> bool:
    """The connector calls the API inside the server under this name (ai_access._edit)."""
    return request.url.hostname == "ai.internal"


async def _out(db: DB, items: list[AdCreative]) -> list[dict]:
    ids = [c.id for c in items]
    users = {}
    uids = {c.created_by for c in items if c.created_by} | {c.decided_by for c in items if c.decided_by}
    if uids:
        users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids)))).all())
    live = await cr.running(db, ids)
    links: dict[int, list[str]] = {}
    for ad_id, cid in (await db.execute(select(AdCreativeAd.ad_id, AdCreativeAd.creative_id).where(AdCreativeAd.creative_id.in_(ids or [0])))).all():
        links.setdefault(cid, []).append(ad_id)
    return [{"id": c.id, "week": c.week, "num": c.num, "code": c.code, "old_code": c.old_code, "branch_id": c.branch_id,
             "audience": c.audience, "hook": c.hook, "text_ru": c.text_ru, "text_kk": c.text_kk,
             "banner_url": c.banner_url, "story_url": c.story_url,
             "banner": files.signed_url(c.banner_key, 3600) or c.banner_url, "story": files.signed_url(c.story_key, 3600) or c.story_url,
             "status": c.status, "comment": c.comment, "via_ai": c.via_ai, "created_by": users.get(c.created_by), "created_at": c.created_at,
             "decided_by": users.get(c.decided_by), "decided_at": c.decided_at, "running": c.id in live, "ads": links.get(c.id, []),
             "unsure": cr.unsure(c), "has_banner": cr.has_banner(c)} for c in items]


@router.get("/ads/creatives")
async def list_creatives(db: DB, actor: Actor = _ads("view"), week: date | None = None, status: str | None = None,
                         audience: str | None = None, branch_id: int | None = None, export: bool = False):
    stmt = select(AdCreative).where(AdCreative.archived_at.is_(None))
    if week:
        stmt = stmt.where(AdCreative.week == cr.monday(week))
    if status:
        stmt = stmt.where(AdCreative.status == status)
    if audience:
        stmt = stmt.where(AdCreative.audience == audience)
    if branch_id:
        stmt = stmt.where((AdCreative.branch_id == branch_id) | AdCreative.branch_id.is_(None))
    items = list(await db.scalars(stmt.order_by(AdCreative.week.desc(), AdCreative.num).limit(500)))
    rows = await _out(db, items)
    if export:
        names = dict((await db.execute(select(Branch.id, Branch.name))).all())
        data = [{**r, "week": r["week"].strftime("%d.%m.%Y"), "branch": names.get(r["branch_id"]) or "Оба", "status": STATUS_RU[r["status"]],
                 "running": "Крутится" if r["running"] else "Не крутится", "ads": ", ".join(r["ads"])} for r in rows]
        cols = [("week", "Неделя"), ("code", "Код"), ("old_code", "Старый код"), ("branch", "Филиал"), ("audience", "Аудитория"),
                ("hook", "Хук"), ("text_ru", "Текст RU"), ("text_kk", "Текст KZ"), ("banner_url", "Баннер 4:5"), ("story_url", "Сторис 9:16"),
                ("status", "Статус"), ("running", "Работает в Meta"), ("comment", "Комментарий директора"), ("ads", "Объявления")]
        return _xlsx("Креативы", cols, data, today(), today())
    cfg = await rep.settings(db)
    return {"items": rows, "me": {"edit": can_edit(actor), "decide": actor.is_owner}, "audiences": cfg["audiences"],
            "signals": await cr.signals(db) if can_edit(actor) else []}


class CreativeIn(In):
    week: date
    num: int | None = Field(default=None, ge=1, le=99)
    branch_id: int | None = None
    audience: str = Field(default="", max_length=64)
    hook: str | None = Field(default=None, max_length=2000)
    text_ru: str | None = Field(default=None, max_length=8000)
    text_kk: str | None = Field(default=None, max_length=8000)
    banner_url: str | None = Field(default=None, max_length=255)
    story_url: str | None = Field(default=None, max_length=255)
    old_code: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, pattern="^(draft|review)$")


def _url(v: str | None) -> str | None:
    v = (v or "").strip() or None
    if v and not v.startswith(("https://", "http://")):
        raise bad_request("Ссылка должна начинаться с https://")
    return v


async def _branch_ok(db: DB, branch_id: int | None) -> None:
    if branch_id is not None:
        b = await db.get(Branch, branch_id)
        if b is None or b.archived_at is not None:
            raise not_found("Филиал")


@router.post("/ads/creatives", status_code=201)
async def create(body: CreativeIn, request: Request, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    await _branch_ok(db, body.branch_id)
    ai = via_ai(request)
    week = cr.monday(body.week)
    num = body.num
    if num is None:
        used = set(await db.scalars(select(AdCreative.num).where(AdCreative.week == week)))
        num = next(i for i in range(1, 100) if i not in used)
    code = cr.make_code(num, week)
    if await cr.by_code(db, cr.code_key(code)) or await db.scalar(select(AdCreative.id).where(AdCreative.code == code)):
        raise conflict(f"Креатив {code} уже есть")
    status = "review" if ai else (body.status or "draft")
    c = AdCreative(week=week, num=num, code=code, old_code=(body.old_code or "").strip() or None, branch_id=body.branch_id,
                   audience=body.audience.strip(), hook=body.hook, text_ru=body.text_ru, text_kk=body.text_kk,
                   banner_url=_url(body.banner_url), story_url=_url(body.story_url), status=status, created_by=actor.id, via_ai=ai,
                   review_since=now() if status == "review" else None)
    db.add(c)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="creative.create", entity="ad_creative", entity_id=c.id, ip=actor.ip,
                      after={"code": code, "status": status, "via_ai": ai})
    await db.commit()
    return (await _out(db, [c]))[0]


class CreativePatch(In):
    branch_id: int | None = None
    audience: str | None = Field(default=None, max_length=64)
    hook: str | None = Field(default=None, max_length=2000)
    text_ru: str | None = Field(default=None, max_length=8000)
    text_kk: str | None = Field(default=None, max_length=8000)
    banner_url: str | None = Field(default=None, max_length=255)
    story_url: str | None = Field(default=None, max_length=255)
    old_code: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, pattern="^(draft|review)$")  # the targetologist sends it for approval


async def _get(db: DB, cid: int) -> AdCreative:
    c = await db.get(AdCreative, cid)
    if c is None or c.archived_at is not None:
        raise not_found("Креатив")
    return c


def _back_to_review(c: AdCreative, before: dict) -> None:
    """An approved (or rejected) creative that was changed goes back to «На одобрении» by itself."""
    if c.status in ("approved", "rejected") and any(before[k] != getattr(c, k) for k in CONTENT):
        c.status, c.review_since = "review", now()


@router.patch("/ads/creatives/{cid}")
async def patch(cid: int, body: CreativePatch, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    c = await _get(db, cid)
    data = body.model_dump(exclude_unset=True)
    if "branch_id" in data:
        await _branch_ok(db, data["branch_id"])
    for k in ("banner_url", "story_url"):
        if k in data:
            data[k] = _url(data[k])
    before = {k: getattr(c, k) for k in (*CONTENT, "status", "old_code")}
    status = data.pop("status", None)
    for k, v in data.items():
        setattr(c, k, v.strip() if isinstance(v, str) and k == "audience" else v)
    _back_to_review(c, before)
    if status and c.status in ("draft", "review", "rejected") and status != c.status:
        c.status = status
        c.review_since = now() if status == "review" else None
    after = {k: getattr(c, k) for k in before}
    await write_audit(db, actor_id=actor.id, action="creative.update", entity="ad_creative", entity_id=c.id, ip=actor.ip,
                      before={k: v for k, v in before.items() if v != after[k]}, after={k: v for k, v in after.items() if v != before[k]})
    await db.commit()
    return (await _out(db, [c]))[0]


@router.post("/ads/creatives/{cid}/file")
async def upload(cid: int, db: DB, kind: str = Form(pattern="^(banner|story)$"), file: UploadFile = File(...),
                 actor: Actor = _ads("view")) -> dict:
    editor(actor)
    c = await _get(db, cid)
    data = await file.read(files.max_bytes() + 1)
    ctype = (file.content_type or "").split(";")[0]
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        raise bad_request("Загрузите JPG или PNG")
    if err := files.check(ctype, data):
        raise bad_request(err)
    before = {k: getattr(c, k) for k in (*CONTENT, "status")}
    setattr(c, f"{kind}_key", files.save(data, ctype))
    _back_to_review(c, before)
    await write_audit(db, actor_id=actor.id, action="creative.file", entity="ad_creative", entity_id=c.id, ip=actor.ip, after={"kind": kind})
    await db.commit()
    return (await _out(db, [c]))[0]


class DecideIn(In):
    approve: bool
    comment: str | None = Field(default=None, max_length=4000)


@router.post("/ads/creatives/{cid}/decide")
async def decide(cid: int, body: DecideIn, request: Request, db: DB, actor: Actor = _ads("view")) -> dict:
    """Only the director, and never through the connector."""
    if not actor.is_owner or via_ai(request):
        raise forbidden("Одобряет и отклоняет креатив только директор")
    c = await _get(db, cid)
    if body.approve:
        if cr.unsure(c):
            raise bad_request("В тексте есть «[уточнить…»: сначала уточните текст")
        if not cr.has_banner(c):
            raise bad_request("Нет баннера 4:5")
    before = c.status
    c.status = "approved" if body.approve else "rejected"
    c.comment = (body.comment or "").strip() or c.comment
    c.decided_by, c.decided_at, c.review_since = actor.id, now(), None
    await write_audit(db, actor_id=actor.id, action="creative.decide", entity="ad_creative", entity_id=c.id, ip=actor.ip,
                      before={"status": before}, after={"status": c.status, "comment": c.comment})
    from app.services.messaging import notify_user

    who = {c.created_by} if c.created_by and c.created_by != actor.id else set()
    who |= set(await _targets(db))
    text = f"Креатив {c.code}: {'одобрен' if body.approve else 'отклонён'}" + (f". {c.comment}" if c.comment else "")
    for uid in who - {actor.id}:
        await notify_user(db, uid, "task", text[:200], link="/ads?tab=creatives")
    if body.approve:
        await cr.autolink(db)
    await db.commit()
    return (await _out(db, [c]))[0]


async def _targets(db: DB) -> list[int]:
    from app.models import Role, UserRole

    rows = (await db.execute(select(User.id, Role.code, Role.name).join(UserRole, UserRole.user_id == User.id)
                             .join(Role, Role.id == UserRole.role_id).where(User.is_active.is_(True), User.archived_at.is_(None)))).all()
    return sorted({u for u, code, name in rows if code in ("target", "targetologist") or "таргет" in (name or "").lower()})


@router.get("/ads/creatives/ads")
async def ad_list(db: DB, actor: Actor = _ads("view")) -> dict:
    """The ads of the integration for tying (campaign → group → ad, with id); those without a creative are red."""
    await cr.autolink(db)
    await db.commit()
    codes = dict((await db.execute(select(AdCreative.id, AdCreative.code))).all())
    return {"items": [{**a, "code": codes.get(a["creative_id"])} for a in await cr.ads(db)]}


class LinkIn(In):
    creative_id: int | None = None


@router.put("/ads/creatives/ads/{ad_id}")
async def link(ad_id: str, body: LinkIn, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    if not any(a["ad_id"] == ad_id for a in await cr.ads(db)):
        raise not_found("Объявление")
    row = await db.scalar(select(AdCreativeAd).where(AdCreativeAd.ad_id == ad_id))
    before = row.creative_id if row else None
    if body.creative_id:
        c = await _get(db, body.creative_id)
        if c.status != "approved":
            raise bad_request("Привязать можно только одобренный креатив")
        if row is None:
            row = AdCreativeAd(ad_id=ad_id, creative_id=c.id, how="manual", by=actor.id)
            db.add(row)
        else:
            row.creative_id, row.how, row.by = c.id, "manual", actor.id
    elif row is not None:
        await db.delete(row)
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="creative.link", entity="ad_creative", entity_id=body.creative_id or before,
                      ip=actor.ip, before={"ad_id": ad_id, "creative_id": before}, after={"ad_id": ad_id, "creative_id": body.creative_id})
    await db.commit()
    return {"ad_id": ad_id, "creative_id": body.creative_id}


@router.get("/ads/creatives/pick")
async def pick(db: DB, actor: Actor = _ads("view")) -> list[dict]:
    rows = await db.scalars(select(AdCreative).where(AdCreative.archived_at.is_(None)).order_by(AdCreative.week.desc(), AdCreative.num).limit(200))
    return [{"id": c.id, "code": c.code, "audience": c.audience, "status": c.status} for c in rows]


RES_COLS = [("week", "Неделя"), ("code", "Код"), ("branch", "Филиал"), ("audience", "Аудитория"), ("spend_usd", "Расход, $"),
            ("spend", "Расход, ₸"), ("results", "Переписки Meta"), ("leads", "Заявки"), ("targeted", "Целевые"), ("booked", "Записи"),
            ("visited", "Пришли"), ("paid", "Купили"), ("revenue", "Выручка, ₸"), ("cpl", "Цена заявки, ₸"), ("cac", "Цена ученика, ₸"),
            ("freq", "Частота"), ("all_leads", "Заявки за всё время"), ("all_paid", "Купили за всё время"), ("all_cac", "Цена ученика за всё время, ₸"),
            ("hint", "Подсказка"), ("decision", "Решение"), ("note", "Комментарий")]


@router.get("/ads/creatives/results")
async def results(db: DB, actor: Actor = _ads("view"), month: str | None = None, date_from: date | None = None,
                  date_to: date | None = None, branch_id: int | None = None, export: bool = False):
    if date_from is None and date_to is None and month is None:
        date_from = cr.monday(today())
        date_to = date_from + timedelta(days=6)
    d1, d2, _ = period(month, date_from, date_to)
    branches = scope(actor, branch_id)
    res = await cr.results(db, d1, d2, branches)
    cfg = res["settings"]
    creatives = {c.id: c for c in await db.scalars(select(AdCreative))}
    freq, _ = await cr.frequency(db, d1, d2)
    # «За всё время»: from the oldest creative's week
    first = min((c.week for c in creatives.values()), default=d1)
    alltime = await cr.results(db, min(first, d1), today(), branches)
    decisions = {x.creative_id: x for x in await db.scalars(select(AdCreativeDecision).where(AdCreativeDecision.week == cr.monday(d1)))}
    month_all = rep.total((await rep.build(db, d2.replace(day=1), d2, None, None))["rows"])
    school_cac = month_all["cac"]
    rows, extra = [], []
    names = res["names"]
    for (key, br), rs in sorted(res["groups"].items(), key=lambda x: (x[0][0], x[0][1] or 0)):
        t = rep.total(rs, branch_id=br, branch=names.get(br) or "Не распределено")
        if not any(t[k] for k in rep.COUNTS):
            continue
        if key.isdigit():
            c = creatives.get(int(key))
            a = rep.total(alltime["groups"].get((key, br), []))
            dec = decisions.get(int(key))
            rows.append({**t, "creative_id": int(key), "code": c.code if c else key, "week": c.week if c else None,
                         "audience": c.audience if c else "", "freq": freq.get(int(key)), "all_leads": a["leads"], "all_paid": a["paid"],
                         "all_cac": a["cac"], "decision": dec.decision if dec else None, "note": dec.note if dec else None})
        else:
            extra.append({**t, "creative_id": None, "code": "Объявления без креатива" if key == "noad:" else "Креатив не определён",
                          "kind": "noad" if key == "noad:" else "none"})
    spend = sum(r["spend"] for r in rows)
    leads = sum(r["leads"] for r in rows)
    avg = spend / leads if leads else None
    for r in rows:
        r["hint"] = cr.hint(r, avg, school_cac, cfg, r["freq"])
    if export:
        data = [{**r, "week": r["week"].strftime("%d.%m.%Y") if r.get("week") else "", "hint": DECISION_RU.get(r.get("hint"), ""),
                 "decision": DECISION_RU.get(r.get("decision"), "")} for r in [*rows, *extra, {**res["total"], "code": "Итого"}]]
        return _xlsx("Итоги по креативам", RES_COLS, data, d1, d2)
    return {"period": [d1, d2], "rows": rows, "extra": extra, "total": res["total"], "avg_cpl": round(avg) if avg else None,
            "school_cac": school_cac, "me": {"edit": can_edit(actor)}, "rate": await rate_now(db),
            "branches": [{"id": i, "name": n} for i, n in sorted(names.items()) if branches is None or i in branches]}


class DecisionIn(In):
    week: date
    decision: str | None = Field(default=None, pattern="^(extend|off|banner|few)$")
    note: str | None = Field(default=None, max_length=2000)


@router.put("/ads/creatives/{cid}/decision")
async def put_decision(cid: int, body: DecisionIn, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    c = await _get(db, cid)
    week = cr.monday(body.week)
    row = await db.scalar(select(AdCreativeDecision).where(AdCreativeDecision.creative_id == c.id, AdCreativeDecision.week == week))
    before = {"decision": row.decision, "note": row.note} if row else None
    if not body.decision:
        if row is not None:
            await db.delete(row)
    elif row is None:
        db.add(AdCreativeDecision(creative_id=c.id, week=week, decision=body.decision, note=(body.note or "").strip() or None, by=actor.id))
    else:
        row.decision, row.note, row.by = body.decision, (body.note or "").strip() or None, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="creative.decision", entity="ad_creative", entity_id=c.id, ip=actor.ip,
                      before=before, after={"week": week.isoformat(), "decision": body.decision, "note": body.note})
    await db.commit()
    return {"creative_id": c.id, "week": week, "decision": body.decision, "note": body.note}


@router.get("/ads/creatives/settings")
async def get_settings(db: DB, actor: Actor = _ads("view")) -> dict:
    cfg = await rep.settings(db)
    names = dict((await db.execute(select(Branch.id, Branch.name).where(Branch.archived_at.is_(None)))).all())
    rate = await rate_now(db)
    return {**{k: cfg[k] for k in (*rep.CREATIVE_DEFAULTS, "budget_usd")}, "rate": rate,
            "budget_kzt": round(cfg["budget_usd"] * rate["usd"]) if rate["usd"] else None,
            "branches": [{"id": i, "name": n} for i, n in sorted(names.items())], "can_edit": actor.is_owner}


class CreativeSettingsIn(In):
    audiences: list[str] = Field(min_length=1, max_length=12)
    aud_shares: dict[str, float]
    branch_shares: dict[str, float] = Field(default_factory=dict)
    cpl_k: float = Field(1.5, ge=1, le=10)
    freq_max: float = Field(3, ge=1, le=20)
    per_week: int = Field(8, ge=1, le=50)
    few: int = Field(5, ge=1, le=100)
    folder: str = Field("", max_length=255)


@router.put("/ads/creatives/settings")
async def put_settings(body: CreativeSettingsIn, db: DB, actor: Actor = _ads("view")) -> dict:
    if not actor.is_owner:
        raise forbidden("Настройки меняет директор")
    auds = list(dict.fromkeys(a.strip()[:64] for a in body.audiences if a.strip()))
    shares = {a: float(v) for a, v in body.aud_shares.items() if a in auds}
    if any(v < 0 for v in shares.values()) or round(sum(shares.values()), 2) != 100:
        raise bad_request("Доли аудиторий в сумме должны давать 100%")
    br = {str(int(k)): float(v) for k, v in body.branch_shares.items()} if body.branch_shares else {}
    if br and (any(v < 0 for v in br.values()) or round(sum(br.values()), 2) != 100):
        raise bad_request("Доли филиалов в сумме должны давать 100%")
    folder = body.folder.strip()
    if folder and not folder.startswith("https://"):
        raise bad_request("Ссылка на папку должна начинаться с https://")
    from app.models import Setting

    before = await rep.settings(db)
    value = {**await rep.raw(db), "audiences": auds, "aud_shares": shares, "branch_shares": br, "cpl_k": body.cpl_k,
             "freq_max": body.freq_max, "per_week": body.per_week, "few": body.few, "folder": folder}
    row = await db.scalar(select(Setting).where(Setting.key == rep.KEY))
    if row is None:
        db.add(Setting(key=rep.KEY, value={"v": value}, updated_by=actor.id))
    else:
        row.value, row.updated_by = {"v": value}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="creative.settings", entity="setting", ip=actor.ip,
                      before={k: before.get(k) for k in rep.CREATIVE_DEFAULTS}, after={k: value[k] for k in rep.CREATIVE_DEFAULTS})
    await db.commit()
    return await get_settings(db, actor)
