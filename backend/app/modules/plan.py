"""«План»: the sales plan by week and branch next to the fact the programme already counts (owner's ТЗ, 08.12.2026).

The plan of a week is its own row (typed by hand or loaded from a file); a week with no row lives by the norm in
force on its Monday. The fact is counted by the day of the event, in school time, by the same rules as the month
of the daily report: a lead by the day it came, a booking / a visit / a sale by the day the lead reached the stage."""
import csv
import io
from datetime import date, time, timedelta

from fastapi import APIRouter, File, UploadFile
from pydantic import Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, forbidden
from app.core.schemas import In
from app.models import Branch, Lead, LeadEvent, LeadStage, Payment, Student, User
from app.models.learning import StudentStatus
from app.models.plan import METRICS, PlanStudents, SalesPlan, SalesPlanNorm
from app.services import crm as crm_svc
from app.services.clock import at_local, today

router = APIRouter(tags=["plan"])
VIEW_ROLES = {"owner", "sales", "office_manager", "branch_admin"}
MAX_WEEKS = 120
FIELDS = {"leads": "leads_plan", "trial_booked": "trial_booked_plan", "trial_visited": "trial_visited_plan", "sales": "sales_plan"}


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _scope(actor: Actor, branch_id: int | None) -> set[int] | None:
    """Owner and the sales department see both branches; an office manager / branch admin sees his own."""
    if not (actor.role_codes & VIEW_ROLES):
        raise forbidden("Раздел «План» доступен руководителю, отделу продаж и офис-менеджерам")
    wide = actor.is_owner or "sales" in actor.role_codes
    mine = None if wide else set(actor.branch_ids)
    if branch_id is not None:
        if mine is not None and branch_id not in mine:
            raise forbidden("Нет доступа к этому филиалу")
        return {branch_id}
    return mine


def _owner(actor: Actor) -> None:
    if not actor.is_owner:
        raise forbidden("План меняет только руководитель")


async def _facts(db: DB, branches: list[int], first: date, last: date) -> dict:
    """{(branch, week_start): {metric: n}} for the weeks first..last (Mondays)."""
    s, e = at_local(first, time(0)), at_local(last + timedelta(days=7), time(0))
    stages = {x.id: x for x in await db.scalars(select(LeadStage))}
    ids = {"trial_booked": [i for i, x in stages.items() if x.code == "trial_booked"],
           "trial_visited": [i for i, x in stages.items() if x.code == "trial_done"],
           "sales": [i for i, x in stages.items() if x.is_won]}
    out: dict = {}

    def add(b, at, key):
        w = monday((at + timedelta(hours=5)).date())  # school time is UTC+5
        row = out.setdefault((b, w), {k: 0 for k in METRICS})
        row[key] += 1

    scope = [Lead.branch_id.in_(branches), crm_svc.not_return()]
    for b, at in (await db.execute(select(Lead.branch_id, Lead.created_at).where(Lead.created_at >= s, Lead.created_at < e, *scope))).all():
        add(b, at, "leads")
    to = LeadEvent.meta["to"].as_integer()
    for key, st in ids.items():
        cond = (LeadEvent.kind == "stage") & to.in_(st or [-1])
        if key == "sales":
            cond = or_(LeadEvent.kind == "sale", cond)
        # a lead counts once a week on a stage, by the first time it got there that week
        rows = (await db.execute(select(Lead.id, Lead.branch_id, func.min(LeadEvent.at)).join(LeadEvent, LeadEvent.lead_id == Lead.id)
                                 .where(LeadEvent.at >= s, LeadEvent.at < e, cond, *scope)
                                 .group_by(Lead.id, Lead.branch_id, func.date_trunc("week", func.timezone("Asia/Qyzylorda", LeadEvent.at))))).all()
        for _, b, at in rows:
            add(b, at, key)
    # Owner, 15.12.2026: former students who came back and paid; a fact apart from «Продажи», no plan of its own
    for b, at in (await db.execute(select(Payment.branch_id, Payment.paid_at).where(
            Payment.branch_id.in_(branches), Payment.category == "course", Payment.is_return.is_(True),
            Payment.paid_at >= s, Payment.paid_at < e))).all():
        w = monday((at + timedelta(hours=5)).date())
        row = out.setdefault((b, w), {k: 0 for k in METRICS})
        row["returned"] = row.get("returned", 0) + 1
    return out


async def _students_now(db: DB, branches: list[int]) -> dict[int, int]:
    return dict((await db.execute(select(Student.branch_id, func.count()).where(
        Student.branch_id.in_(branches), Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE)
        .group_by(Student.branch_id))).all())


async def snapshot_students(db: DB) -> int:
    """Nightly: the running week's number of active students, so the week keeps it when it is over."""
    w = monday(today())
    branches = list(await db.scalars(select(Branch.id).where(Branch.archived_at.is_(None))))
    now_ = await _students_now(db, branches)
    for b in branches:
        row = await db.scalar(select(PlanStudents).where(PlanStudents.branch_id == b, PlanStudents.week_start == w))
        if row is None:
            db.add(PlanStudents(branch_id=b, week_start=w, students=now_.get(b, 0)))
        else:
            row.students = now_.get(b, 0)
    await db.commit()
    return len(branches)


def _pct(fact: int, plan: int) -> int | None:
    return round(100 * fact / plan) if plan else None


async def weeks(db: DB, branches: set[int] | None, date_from: date | None, date_to: date | None) -> dict:
    all_b = list(await db.scalars(select(Branch).where(Branch.archived_at.is_(None)).order_by(Branch.id)))
    bs = [b for b in all_b if branches is None or b.id in branches]
    ids = [b.id for b in bs]
    t = today()
    first = monday(date_from or t.replace(day=1))
    last = monday(date_to or (t.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
    if last < first:
        raise bad_request("Дата «по» раньше даты «с»")
    if (last - first).days // 7 >= MAX_WEEKS:
        raise bad_request("Слишком большой период")
    plans = {(p.branch_id, p.week_start): p for p in await db.scalars(select(SalesPlan).where(
        SalesPlan.branch_id.in_(ids), SalesPlan.week_start >= first, SalesPlan.week_start <= last))}
    norms = list(await db.scalars(select(SalesPlanNorm).where(SalesPlanNorm.branch_id.in_(ids)).order_by(SalesPlanNorm.valid_from)))
    facts = await _facts(db, ids, first, min(last, monday(t))) if first <= monday(t) else {}
    snaps = {(x.branch_id, x.week_start): x.students for x in await db.scalars(select(PlanStudents).where(
        PlanStudents.branch_id.in_(ids), PlanStudents.week_start >= first, PlanStudents.week_start <= last))}
    live = await _students_now(db, ids)
    names = dict((await db.execute(select(User.id, User.full_name))).all()) if norms else {}
    rows = []
    w = first
    while w <= last:
        for b in bs:
            p = plans.get((b.id, w))
            norm = next((n for n in reversed(norms) if n.branch_id == b.id and n.valid_from <= w), None)
            plan = ({k: getattr(p, f) for k, f in FIELDS.items()} if p else
                    {k: getattr(norm, k) for k in METRICS} if norm else {k: 0 for k in METRICS})
            cur, past = w == monday(t), w < monday(t)
            fact = {"returned": 0, **facts.get((b.id, w), {k: 0 for k in METRICS})} if (cur or past) else None
            # «plan for today» of the running week: the week's plan × the working days gone / 6 (Sunday is a day off)
            gone = min(t.weekday() + 1, 6) if cur else None
            rows.append({
                "branch_id": b.id, "branch": b.name, "week_start": w.isoformat(), "week_end": (w + timedelta(days=6)).isoformat(),
                "current": cur, "source": p.source if p else "norm" if norm else None, "comment": p.comment if p else None,
                "plan": plan, "fact": fact,
                "percent": {k: _pct(fact[k], plan[k]) for k in METRICS} if fact else None,
                "plan_today": {k: round(plan[k] * gone / 6) for k in METRICS} if cur else None,
                "students_target": p.students_target if p else None,
                "students": live.get(b.id, 0) if cur else snaps.get((b.id, w)) if past else None,
                "sales_manager": names.get(norm.sales_manager_id) if norm else None,
                "office_manager": names.get(norm.office_manager_id) if norm else None})
        w += timedelta(days=7)
    return {"date_from": first.isoformat(), "date_to": (last + timedelta(days=6)).isoformat(), "today": t.isoformat(), "weeks": rows,
            "branches": [{"id": b.id, "name": b.name} for b in bs]}


@router.get("/plans")
async def get_plans(db: DB, actor: Actor = require_staff(), branch_id: int | None = None,
                    date_from: date | None = None, date_to: date | None = None) -> dict:
    out = await weeks(db, _scope(actor, branch_id), date_from, date_to)
    out["can_edit"] = actor.is_owner
    return out


@router.get("/plans/monthly")
async def get_monthly(db: DB, actor: Actor = require_staff(), branch_id: int | None = None,
                      date_from: date | None = None, date_to: date | None = None) -> dict:
    """The same by months: a week belongs to the month of its Monday. The last row is the whole period."""
    data = await weeks(db, _scope(actor, branch_id), date_from, date_to)
    acc: dict = {}
    for r in data["weeks"]:
        m = acc.setdefault((r["week_start"][:7], r["branch_id"]), {
            "month": r["week_start"][:7], "branch_id": r["branch_id"], "branch": r["branch"],
            "plan": {k: 0 for k in METRICS}, "fact": {k: 0 for k in (*METRICS, "returned")}, "students_target": None, "students": None})
        for k in METRICS:
            m["plan"][k] += r["plan"][k]
        for k in (*METRICS, "returned"):
            m["fact"][k] += (r["fact"] or {}).get(k, 0)
        m["students_target"] = r["students_target"] if r["students_target"] is not None else m["students_target"]
        m["students"] = r["students"] if r["students"] is not None else m["students"]
    months = list(acc.values())
    total = {"plan": {k: sum(m["plan"][k] for m in months) for k in METRICS}, "fact": {k: sum(m["fact"][k] for m in months) for k in (*METRICS, "returned")}}
    for m in [*months, total]:
        m["percent"] = {k: _pct(m["fact"][k], m["plan"][k]) for k in METRICS}
    return {"date_from": data["date_from"], "date_to": data["date_to"], "months": months, "total": total, "branches": data["branches"]}


@router.get("/plans/norm")
async def get_norm(db: DB, actor: Actor = require_staff(), branch_id: int | None = None) -> list[dict]:
    """The norm in force and the ones that come after it, by branch."""
    scope = _scope(actor, branch_id)
    names = dict((await db.execute(select(User.id, User.full_name))).all())
    out = []
    for b in await db.scalars(select(Branch).where(Branch.archived_at.is_(None)).order_by(Branch.id)):
        if scope is not None and b.id not in scope:
            continue
        rows = list(await db.scalars(select(SalesPlanNorm).where(SalesPlanNorm.branch_id == b.id).order_by(SalesPlanNorm.valid_from)))
        cur = next((n for n in reversed(rows) if n.valid_from <= today()), None)
        for n in rows:
            out.append({"id": n.id, "branch_id": b.id, "branch": b.name, "valid_from": n.valid_from.isoformat(), "current": n is cur,
                        **{k: getattr(n, k) for k in METRICS}, "sales_manager_id": n.sales_manager_id, "office_manager_id": n.office_manager_id,
                        "sales_manager": names.get(n.sales_manager_id), "office_manager": names.get(n.office_manager_id)})
    return out


class NormIn(In):
    branch_id: int
    valid_from: date
    leads: int = Field(ge=0, le=100_000)
    trial_booked: int = Field(ge=0, le=100_000)
    trial_visited: int = Field(ge=0, le=100_000)
    sales: int = Field(ge=0, le=100_000)
    sales_manager_id: int | None = None
    office_manager_id: int | None = None


async def _branch(db: DB, branch_id: int) -> Branch:
    b = await db.get(Branch, branch_id)
    if b is None or b.archived_at is not None:
        raise bad_request("Филиал не найден")
    return b


@router.put("/plans/norm")
async def put_norm(body: NormIn, db: DB, actor: Actor = require_staff()) -> dict:
    _owner(actor)
    await _branch(db, body.branch_id)
    if body.valid_from.weekday() != 0:
        raise bad_request("Норма действует с понедельника")
    if body.valid_from < monday(today()):
        raise bad_request("Новая норма не меняет прошедшие недели: выберите текущую или будущую неделю")
    n = await db.scalar(select(SalesPlanNorm).where(SalesPlanNorm.branch_id == body.branch_id, SalesPlanNorm.valid_from == body.valid_from))
    if n is None:
        n = SalesPlanNorm(branch_id=body.branch_id, valid_from=body.valid_from)
        db.add(n)
    before = {k: getattr(n, k) for k in METRICS}
    for k in (*METRICS, "sales_manager_id", "office_manager_id"):
        setattr(n, k, getattr(body, k))
    n.updated_by = actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="plan.norm", entity="sales_plan_norm", entity_id=n.id, branch_id=n.branch_id, ip=actor.ip,
                      before=before, after={"valid_from": n.valid_from.isoformat(), **{k: getattr(n, k) for k in METRICS}})
    await db.commit()
    return {"id": n.id}


class WeekIn(In):
    branch_id: int
    week_start: date
    leads: int | None = Field(default=None, ge=0, le=100_000)
    trial_booked: int | None = Field(default=None, ge=0, le=100_000)
    trial_visited: int | None = Field(default=None, ge=0, le=100_000)
    sales: int | None = Field(default=None, ge=0, le=100_000)
    students_target: int | None = Field(default=None, ge=0, le=1_000_000)
    comment: str | None = Field(default=None, max_length=255)


async def _row(db: DB, branch_id: int, w: date) -> tuple[SalesPlan, bool]:
    """The week's own row; a new one starts from the norm, so that changing one number keeps the others."""
    p = await db.scalar(select(SalesPlan).where(SalesPlan.branch_id == branch_id, SalesPlan.week_start == w))
    if p is not None:
        return p, False
    norm = await db.scalar(select(SalesPlanNorm).where(SalesPlanNorm.branch_id == branch_id, SalesPlanNorm.valid_from <= w)
                           .order_by(SalesPlanNorm.valid_from.desc()).limit(1))
    p = SalesPlan(branch_id=branch_id, week_start=w, week_end=w + timedelta(days=6),
                  **{f: getattr(norm, k) if norm else 0 for k, f in FIELDS.items()})
    db.add(p)
    return p, True


@router.patch("/plans/week")
async def patch_week(body: WeekIn, db: DB, actor: Actor = require_staff()) -> dict:
    """The director changes one week (a holiday week, say). The other weeks stay as they were."""
    _owner(actor)
    await _branch(db, body.branch_id)
    if body.week_start.weekday() != 0:
        raise bad_request("Неделя начинается с понедельника")
    p, _ = await _row(db, body.branch_id, body.week_start)
    before = {k: getattr(p, f) for k, f in FIELDS.items()} | {"students_target": p.students_target}
    sent = body.model_fields_set
    for k, f in FIELDS.items():
        if k in sent and getattr(body, k) is not None:
            setattr(p, f, getattr(body, k))
    if "students_target" in sent:
        p.students_target = body.students_target
    if "comment" in sent:
        p.comment = (body.comment or "").strip() or None
    p.source, p.updated_by = "manual", actor.id
    await db.flush()
    await write_audit(db, actor_id=actor.id, action="plan.week", entity="sales_plan", entity_id=p.id, branch_id=p.branch_id, ip=actor.ip,
                      before=before, after={"week_start": p.week_start.isoformat(), **{k: getattr(p, f) for k, f in FIELDS.items()},
                                            "students_target": p.students_target},
                      note=f"План недели {p.week_start:%d.%m.%Y}")
    await db.commit()
    return {"id": p.id}


HEAD = ("week_start", "branch_id", "leads_plan", "trial_booked_plan", "trial_visited_plan", "sales_plan", "students_target")


def parse_csv(raw: bytes, branches: set[int]) -> tuple[list[dict], list[str]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise bad_request("Файл должен быть в кодировке UTF-8") from None
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or any(h not in [x.strip() for x in reader.fieldnames] for h in HEAD):
        raise bad_request("В файле нет нужных столбцов: " + ", ".join(HEAD))
    rows, errors, seen = [], [], set()
    for i, r in enumerate(reader, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if not any(r.values()):
            continue
        try:
            w = date.fromisoformat(r["week_start"])
            b = int(r["branch_id"])
            nums = {h: int(r[h]) for h in HEAD[2:]}
        except ValueError:
            errors.append(f"Строка {i}: дата в виде ГГГГ-ММ-ДД, остальное целыми числами")
            continue
        if w.weekday() != 0:
            errors.append(f"Строка {i}: {w:%d.%m.%Y} не понедельник")
        elif b not in branches:
            errors.append(f"Строка {i}: филиала {b} нет")
        elif any(v < 0 or v > 1_000_000 for v in nums.values()):
            errors.append(f"Строка {i}: числа не меньше нуля")
        elif (b, w) in seen:
            errors.append(f"Строка {i}: неделя {w:%d.%m.%Y} этого филиала уже есть в файле выше")
        else:
            seen.add((b, w))
            rows.append({"week_start": w, "branch_id": b, **nums})
        if len(rows) > 2000 or len(errors) > 50:
            break
    return rows, errors


@router.post("/plans/import")
async def import_plan(db: DB, file: UploadFile = File(...), commit: bool = False, actor: Actor = require_staff()) -> dict:
    """The plan from a CSV file. First a preview (how many weeks are new, how many change); `commit=true` writes it."""
    _owner(actor)
    raw = await file.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise bad_request("Файл больше 512 КБ")
    branches = set(await db.scalars(select(Branch.id).where(Branch.archived_at.is_(None))))
    rows, errors = parse_csv(raw, branches)
    added = changed = same = 0
    for r in rows:
        p = await db.scalar(select(SalesPlan).where(SalesPlan.branch_id == r["branch_id"], SalesPlan.week_start == r["week_start"]))
        vals = {h: r[h] for h in HEAD[2:]}
        if p is None:
            added += 1
        elif all(getattr(p, h) == v for h, v in vals.items()):
            same += 1
            continue
        else:
            changed += 1
        if commit and not errors:
            if p is None:
                p = SalesPlan(branch_id=r["branch_id"], week_start=r["week_start"], week_end=r["week_start"] + timedelta(days=6))
                db.add(p)
            for h, v in vals.items():
                setattr(p, h, v)
            p.source, p.updated_by = "import", actor.id
    out = {"rows": len(rows), "added": added, "changed": changed, "same": same, "errors": errors, "saved": bool(commit and not errors)}
    if out["saved"]:
        await write_audit(db, actor_id=actor.id, action="plan.import", entity="sales_plan", ip=actor.ip,
                          after={"added": added, "changed": changed}, note=(file.filename or "")[:120])
        await db.commit()
    return out


def _targetologist(actor: Actor) -> bool:
    """Owner, 17.12.2026: the targetologist sees the leads plan (both branches), nothing of sales."""
    return any("таргет" in (actor.all_roles.get(c) or "").lower() for c in actor.role_codes)


@router.get("/plans/tile")
async def tile(db: DB, actor: Actor = require_staff()) -> list[dict]:
    """The running week for the dashboard: sales and leads, fact of plan, by branch. The same numbers as the section."""
    leads_only = not (actor.role_codes & VIEW_ROLES)
    if leads_only and not _targetologist(actor):
        return []
    w = monday(today())
    data = await weeks(db, None if leads_only else _scope(actor, None), w, w)
    keys = ("leads",) if leads_only else METRICS
    return [{"branch_id": r["branch_id"], "branch": r["branch"], "week_start": r["week_start"], "leads_only": leads_only,
             **{k: {"plan": r["plan"][k], "fact": r["fact"][k], "percent": r["percent"][k], "plan_today": r["plan_today"][k]} for k in keys}}
            for r in data["weeks"]]
