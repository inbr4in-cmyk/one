"""«Отчёт таргетолога»: the new tab of «Реклама» (owner's ТЗ, 20.12.2026). The old «Дашборд» / «Отчёт» stay as they are.

Director (owner): everything, the settings. Targetologist (role «таргет»): every screen and branch, the codes, his fields
of a campaign and the day comments. Anyone else who opens «Реклама»: the summary and campaigns of his own branches."""
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import delete, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor
from app.core.errors import bad_request, forbidden, not_found
from app.core.schemas import In
from app.models import AdCampaign, AdDayNote, Branch, FxRate, Setting
from app.modules.finance.ads import _ads
from app.services import ad_report as rep
from app.services import crm as crm_svc
from app.services.ad_campaigns import campaigns, code_norm, idle
from app.services.clock import today

router = APIRouter(tags=["ads"])

SCREENS = ("summary", "days", "campaigns", "settings")


def is_target(actor: Actor) -> bool:
    return any(c in ("target", "targetologist") or "таргет" in (actor.all_roles.get(c) or "").lower() for c in actor.role_codes)


def full(actor: Actor) -> bool:
    return actor.is_owner or is_target(actor) or (actor.can("finance", "view") and actor.branches_for("finance", "view") is None)


def editor(actor: Actor) -> None:
    if not (actor.is_owner or is_target(actor)):
        raise forbidden("Менять может директор или таргетолог")


def period(month: str | None, date_from: date | None, date_to: date | None) -> tuple[date, date, date | None]:
    """(from, to, the month or None). «с — по» wins over the month; the default is the running month."""
    if date_from or date_to:
        d1, d2 = date_from or date_to, date_to or date_from
        if d1 > d2:
            d1, d2 = d2, d1
        if (d2 - d1).days > 366:
            raise bad_request("Слишком большой период")
        return d1, d2, None
    try:
        m = date.fromisoformat(f"{month}-01") if month else today().replace(day=1)
    except ValueError:
        raise bad_request("Месяц в виде ГГГГ-ММ") from None
    end = (m + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return m, end, m


def scope(actor: Actor, branch_id: int | None) -> set[int] | None:
    allowed = None if full(actor) else set(actor.branch_ids)
    if branch_id:
        if allowed is not None and branch_id not in allowed:
            raise forbidden("Нет доступа к этому филиалу")
        return {branch_id}
    return allowed


async def rate_now(db: DB) -> dict:
    row = await db.scalar(select(FxRate).where(FxRate.code == "USD", FxRate.day <= today()).order_by(FxRate.day.desc()).limit(1))
    return {"usd": float(row.kzt) if row else None, "day": row.day if row else None}


async def plan_block(db: DB, month: date, branches: set[int] | None) -> dict:
    """Plan of the month from «Планы» (weeks by their Monday) against the target fact of the same dates; the gray
    number is the fact of every source from the plans section."""
    from app.modules import plan

    d1, d2 = rep.month_weeks(month)
    data = await plan.weeks(db, branches, d1, d2 - timedelta(days=6))
    fact = await rep.build(db, d1, min(d2, today()), branches, None)
    keys = {"leads": "leads", "trial_booked": "booked", "trial_visited": "visited", "sales": "paid"}
    gone = max(0, min((today() - d1).days + 1, (d2 - d1).days + 1))
    span = (d2 - d1).days + 1
    out = []
    for b in data["branches"]:
        ws = [w for w in data["weeks"] if w["branch_id"] == b["id"]]
        mine = [r for r in fact["rows"] if r["branch_id"] == b["id"]]
        row = {"branch_id": b["id"], "branch": b["name"]}
        for k, f in keys.items():
            p = sum(w["plan"][k] for w in ws)
            t = sum(r[f] for r in mine)
            row[k] = {"plan": p, "fact": t, "all": sum((w["fact"] or {}).get(k, 0) for w in ws),
                      "percent": round(100 * t / p) if p else None,
                      "forecast": round(t / gone * span) if gone and today() <= d2 else t if gone else None}
        out.append(row)
    tot = {"branch_id": None, "branch": "Итого"}
    for k in keys:
        p, t = sum(r[k]["plan"] for r in out), sum(r[k]["fact"] for r in out)
        fc = [r[k]["forecast"] for r in out if r[k]["forecast"] is not None]
        tot[k] = {"plan": p, "fact": t, "all": sum(r[k]["all"] for r in out), "percent": round(100 * t / p) if p else None,
                  "forecast": sum(fc) if fc else None}
    return {"date_from": d1, "date_to": d2, "rows": [*out, tot]}


DAY_COLS = [("day", "Дата"), ("branch", "Филиал"), ("campaign", "Кампания"), ("spend_usd", "Расход, $"), ("rate", "Курс НБК"),
            ("spend", "Расход, ₸"), ("impressions", "Показы"), ("clicks", "Клики"), ("ctr", "CTR, %"), ("results", "Переписки Meta"),
            ("leads", "Заявки"), ("targeted", "Целевые"), ("booked", "Записи"), ("visited", "Пришли"), ("paid", "Оплаты"),
            ("revenue", "Выручка, ₸"), ("cpl", "CPL заявки, ₸"), ("cpl_target", "CPL целевого, ₸"), ("target_share", "Доля целевых, %"),
            ("booked_conv", "Конверсия в запись, %"), ("cac", "CAC, ₸"), ("roas", "ROAS"), ("mismatch", "Meta − CRM"), ("note", "Комментарий")]
CAMP_COLS = [("campaign", "Кампания"), ("branch", "Филиал"), ("code", "Код"), ("first_day", "Запуск"), ("status", "Статус"),
             *[c for c in DAY_COLS[3:-1] if c[0] != "rate"], ("goal", "Цель и аудитория"), ("creative", "Креатив и гипотеза"),
             ("budget", "Плановый бюджет, ₸"), ("decision", "Решение и следующий шаг")]
SUM_COLS = [("branch", "Филиал"), *[c for c in DAY_COLS[3:-1] if c[0] != "rate"]]


@router.get("/ads/target-report")
async def target_report(db: DB, actor: Actor = _ads("view"), screen: str = "summary", month: str | None = None,
                        date_from: date | None = None, date_to: date | None = None, branch_id: int | None = None,
                        campaign_id: str | None = None, export: bool = False):
    if screen not in SCREENS:
        raise bad_request("Нет такого экрана")
    if screen in ("days", "settings") and not full(actor):
        raise forbidden()
    me = {"full": full(actor), "edit": actor.is_owner or is_target(actor), "settings": actor.is_owner}
    branches = scope(actor, branch_id)
    if screen == "settings":
        return await settings_view(db, me)
    d1, d2, m = period(month, date_from, date_to)
    data = await rep.build(db, d1, d2, branches, campaign_id)
    head = {"me": me, "period": [d1, d2], "month": m.isoformat()[:7] if m else None,
            "branches": [{"id": i, "name": n} for i, n in sorted(data["names"].items()) if branches is None or i in branches],
            "campaign_list": [{"id": c["id"], "name": c["name"]} for c in data["campaigns"].values()]}
    if screen == "days":
        if export:
            return _xlsx("По дням", DAY_COLS, data["rows"], d1, d2)
        return {**head, "rows": data["rows"], "total": rep.total(data["rows"])}
    if screen == "campaigns":
        rows = rep.campaign_rows(data, today())
        if export:
            return _xlsx("Кампании", CAMP_COLS, rows, d1, d2)
        return {**head, "rows": rows, "total": rep.total(data["rows"])}
    by: dict = {}
    for r in data["rows"]:
        by.setdefault((r["branch_id"] or 0, r["branch"]), []).append(r)
    rows = [rep.total(rs, branch_id=b or None, branch=n) for (b, n), rs in sorted(by.items(), key=lambda x: (x[0][0] == 0, x[0][1]))]
    total = rep.total(data["rows"], branch_id=None, branch="Школа")
    if export:
        return _xlsx("Сводка", SUM_COLS, [*rows, total], d1, d2)
    out = {**head, "rows": rows, "total": total, "assigned": await rep.assigned(db, d1, d2, branches)}
    if m:
        cfg = await rep.settings(db)
        month_all = await rep.build(db, d1, d2, None, None)
        spent = round(sum(r["spend"] for r in month_all["rows"]))
        spent_usd = round(sum(r["spend_usd"] for r in month_all["rows"]), 2)
        rate = (await rate_now(db))["usd"]
        b_usd = cfg["budget_usd"]  # the director's $700 (26.12.2026): kept in dollars like Meta's spend
        b_kzt = round(b_usd * rate) if rate else None
        out["budget"] = {"budget_usd": b_usd, "spent_usd": spent_usd, "left_usd": round(b_usd - spent_usd, 2),
                         "budget": b_kzt, "spent": spent, "left": b_kzt - spent if b_kzt is not None else None,
                         "warn": spent_usd > 0.9 * b_usd, "rate": rate}
        out["plan"] = await plan_block(db, m, branches)
    out["idle"] = [{"id": c["id"], "name": c["name"], "last_spend": c["last_spend"]} for c in data["campaigns"].values()
                   if idle(c) and c["last_spend"] and c["last_spend"] >= d1 - timedelta(days=31)
                   and (branches is None or c["branch_id"] in branches)]
    return out


def _xlsx(title: str, cols, rows: list[dict], d1: date, d2: date):
    from app.modules.methodist import xlsx

    status = {"active": "Крутится", "idle": "Не крутится"}
    data = [{**r, "status": status.get(r.get("status"), r.get("status"))} for r in rows]
    return xlsx({"title": title, "cols": [{"key": k, "title": t} for k, t in cols], "rows": data},
                f"target-{title.replace(' ', '-')}-{d1}-{d2}.xlsx".encode("ascii", "ignore").decode() or "target.xlsx")


async def settings_view(db: DB, me: dict) -> dict:
    cfg = await rep.settings(db)
    names = dict((await db.execute(select(Branch.id, Branch.name).where(Branch.archived_at.is_(None)))).all())
    camps = await campaigns(db)
    return {"me": me, **cfg, "rate": await rate_now(db), "kinds": [{"code": k, "name": v} for k, v in crm_svc.LOST_KINDS.items()],
            "branches": [{"id": i, "name": n} for i, n in sorted(names.items())],
            "campaigns": [{"id": c["id"], "name": c["name"], "branch_id": c["branch_id"], "branch_set": c["branch_set"],
                           "branch": names.get(c["branch_id"]), "code": c["code"], "last_spend": c["last_spend"], "idle": idle(c)}
                          for c in camps]}


class SettingsIn(In):
    budget_usd: float = Field(ge=0, le=1_000_000)
    unqualified: list[str] = Field(default_factory=list, max_length=20)


@router.put("/ads/target-report/settings")
async def put_settings(body: SettingsIn, db: DB, actor: Actor = _ads("view")) -> dict:
    if not actor.is_owner:
        raise forbidden("Настройки отчёта меняет директор")
    bad = [k for k in body.unqualified if k not in crm_svc.LOST_KINDS]
    if bad:
        raise bad_request("Нет такой причины отказа")
    before = await rep.settings(db)
    value = {**await rep.raw(db), "budget_usd": round(body.budget_usd, 2), "unqualified": list(dict.fromkeys(body.unqualified))}
    row = await db.scalar(select(Setting).where(Setting.key == rep.KEY))
    if row is None:
        row = Setting(key=rep.KEY, value={"v": value}, updated_by=actor.id)
        db.add(row)
    else:
        row.value, row.updated_by = {"v": value}, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="ad_report.settings", entity="setting", entity_id=row.id, ip=actor.ip,
                      before=before, after=value)
    await db.commit()
    return await settings_view(db, {"full": True, "edit": True, "settings": True})


class CampaignIn(In):
    branch_id: int | None = None
    code: str | None = Field(default=None, max_length=32)
    goal: str | None = Field(default=None, max_length=4000)
    creative: str | None = Field(default=None, max_length=4000)
    budget: int | None = Field(default=None, ge=0, le=1_000_000_000)
    decision: str | None = Field(default=None, max_length=4000)


FIELDS = ("branch_id", "code", "goal", "creative", "budget", "decision")


@router.put("/ads/target-report/campaigns/{campaign_id}")
async def put_campaign(campaign_id: str, body: CampaignIn, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    known = {c["id"]: c for c in await campaigns(db)}
    if campaign_id not in known:
        raise not_found("Кампания")
    data = body.model_dump(exclude_unset=True)
    if "branch_id" in data:
        if not actor.is_owner:
            raise forbidden("Филиал кампании выбирает директор")
        if data["branch_id"] is not None:
            b = await db.get(Branch, data["branch_id"])
            if b is None or b.archived_at is not None:
                raise not_found("Филиал")
    if "code" in data:
        code = " ".join((data["code"] or "").split()) or None
        if code:
            n = code_norm(code)
            if len(n) < 2:
                raise bad_request("Код слишком короткий")
            for other in await db.scalars(select(AdCampaign).where(AdCampaign.code.is_not(None), AdCampaign.campaign_id != campaign_id)):
                if code_norm(other.code) == n:
                    raise bad_request(f"Код {code} уже у другой кампании")
        data["code"] = code
    for k in ("goal", "creative", "decision"):
        if k in data:
            data[k] = (data[k] or "").strip() or None
    row = await db.scalar(select(AdCampaign).where(AdCampaign.campaign_id == campaign_id))
    if row is None:
        row = AdCampaign(campaign_id=campaign_id)
        db.add(row)
    before = {k: getattr(row, k, None) for k in FIELDS}
    for k, v in data.items():
        setattr(row, k, v)
    row.updated_by = actor.id
    await db.flush()
    after = {k: getattr(row, k) for k in FIELDS}
    await write_audit(db, actor_id=actor.id, action="ad_report.campaign", entity="ad_campaign", entity_id=row.id, ip=actor.ip,
                      before={k: v for k, v in before.items() if before[k] != after[k]},
                      after={"campaign": known[campaign_id]["name"], **{k: v for k, v in after.items() if before[k] != after[k]}})
    await db.commit()
    return {"id": campaign_id, **after}


class NoteIn(In):
    day: date
    branch_id: int | None = None
    campaign_id: str | None = Field(default=None, max_length=64)
    text: str = Field(default="", max_length=2000)


@router.put("/ads/target-report/notes")
async def put_note(body: NoteIn, db: DB, actor: Actor = _ads("view")) -> dict:
    editor(actor)
    key = (AdDayNote.day == body.day, AdDayNote.branch_id == (body.branch_id or 0), AdDayNote.campaign_id == (body.campaign_id or ""))
    row = await db.scalar(select(AdDayNote).where(*key))
    before = row.text if row else None
    text = body.text.strip()
    if not text:
        await db.execute(delete(AdDayNote).where(*key))
    elif row is None:
        row = AdDayNote(day=body.day, branch_id=body.branch_id or 0, campaign_id=body.campaign_id or "", text=text, updated_by=actor.id)
        db.add(row)
    else:
        row.text, row.updated_by = text, actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="ad_report.note", entity="ad_day_note", entity_id=row.id if row and text else None,
                      ip=actor.ip, before={"text": before}, after={"day": body.day.isoformat(), "branch_id": body.branch_id,
                                                                    "campaign_id": body.campaign_id, "text": text or None})
    await db.commit()
    return {"text": text or None}
