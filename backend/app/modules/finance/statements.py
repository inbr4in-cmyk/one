"""Finance reports the owner asked for on 11.12.2026, next to the profit and loss that was already there:
the cash flow (opening balance + money in − money out = closing balance) and the turnover sheet
(balance at the start, turnover of the month, balance at the end) for the school's money, the staff and the students.

Money in is the students' payments, money out is refunds and expenses; a salary payout («Рассчитаться») is an expense
of its day, so it is in the cash flow by itself. The opening balance is counted from everything entered in the
programme, it is not a bank statement."""
from datetime import date, time, timedelta

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, require
from app.core.errors import bad_request
from app.models import Accrual, Branch, Expense, ExpenseCategory, Payment, Refund, Student, User
from app.models.learning import BalanceEntry
from app.models.payroll import StaffPayout
from app.modules.finance.payroll import PAYOUTS_FROM
from app.modules.finance.router import _branches, _xlsx, month_bounds
from app.services.clock import at_local, period_of, today

router = APIRouter(tags=["finance"])
METHODS = {"cash": "Наличные", "kaspi": "Kaspi", "card": "Карта", "transfer": "Перевод на счёт", "online": "Онлайн"}
CATEGORIES = {"course": "Обучение", "book": "Книги", "subscription": "Абонемент", "test": "Тест", "other": "Другое"}


def _span(period: str | None, date_from: date | None, date_to: date | None) -> tuple[date, date]:
    """[start, end) in school days."""
    if date_from or date_to:
        s, e = date_from or date(2000, 1, 1), (date_to or today()) + timedelta(days=1)
        if e <= s:
            raise bad_request("Дата «по» раньше даты «с»")
        return s, e
    s, e, _, _ = month_bounds(period or period_of(today()))
    return s, e


async def _money(db: DB, s: date, e: date) -> dict:
    """Everything that moved in [s, e) by branch (None = an expense of the whole network)."""
    a, b = at_local(s, time(0)), at_local(e, time(0))
    pay = (await db.execute(select(Payment.branch_id, Payment.method, Payment.category, func.sum(Payment.amount))
                            .where(Payment.paid_at >= a, Payment.paid_at < b).group_by(Payment.branch_id, Payment.method, Payment.category))).all()
    ref = (await db.execute(select(Payment.branch_id, func.sum(Refund.amount)).join(Payment, Payment.id == Refund.payment_id)
                            .where(Refund.created_at >= a, Refund.created_at < b).group_by(Payment.branch_id))).all()
    exp = (await db.execute(select(Expense.branch_id, Expense.category_id, func.sum(Expense.amount))
                            .where(Expense.archived_at.is_(None), Expense.spent_on >= s, Expense.spent_on < e)
                            .group_by(Expense.branch_id, Expense.category_id))).all()
    return {"pay": [(x[0], x[1], x[2], int(x[3])) for x in pay], "ref": {x[0]: int(x[1]) for x in ref},
            "exp": [(x[0], x[1], int(x[2])) for x in exp]}


async def cashflow(db: DB, branches: set[int] | None, s: date, e: date) -> dict:
    all_b = list(await db.scalars(select(Branch).where(Branch.archived_at.is_(None)).order_by(Branch.id)))
    bs = [b for b in all_b if branches is None or b.id in branches]
    cats = {c.id: c.name for c in await db.scalars(select(ExpenseCategory))}
    before, cur = await _money(db, date(2000, 1, 1), s), await _money(db, s, e)

    def block(key: int | None, name: str) -> dict:
        def net(m: dict) -> int:
            return (sum(v for b, _, _, v in m["pay"] if b == key) - m["ref"].get(key, 0) - sum(v for b, _, v in m["exp"] if b == key))

        by_method: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        split = {"pay": 0, "book": 0, "other": 0}  # owner 14.12: «Оплата» (lessons) and «Книга» apart
        for b, method, cat, v in cur["pay"]:
            if b == key:
                split["book" if cat == "book" else "pay" if cat in ("course", "subscription") else "other"] += v
                by_method[METHODS.get(method, method)] = by_method.get(METHODS.get(method, method), 0) + v
                by_cat[CATEGORIES.get(cat, cat)] = by_cat.get(CATEGORIES.get(cat, cat), 0) + v
        out_cat: dict[str, int] = {}
        for b, cid, v in cur["exp"]:
            if b == key:
                out_cat[cats.get(cid, "?")] = out_cat.get(cats.get(cid, "?"), 0) + v
        opening, money_in = net(before), sum(by_method.values())
        refunds = cur["ref"].get(key, 0)
        money_out = refunds + sum(out_cat.values())
        return {"branch_id": key, "branch": name, "opening": opening, "in": money_in, "in_by_method": by_method, "in_by_category": by_cat, "in_split": split,
                "refunds": refunds, "out_by_category": out_cat, "out": money_out, "closing": opening + money_in - money_out}

    rows = [block(b.id, b.name) for b in bs]
    if branches is None:  # shared expenses belong to no branch: they are in the total as a line of their own
        shared = block(None, "Общие расходы сети")
        if shared["out"] or shared["opening"]:
            rows.append(shared)
    total = {k: sum(r[k] for r in rows) for k in ("opening", "in", "refunds", "out", "closing")}
    for k in ("in_by_method", "in_by_category", "in_split", "out_by_category"):
        acc: dict[str, int] = {}
        for r in rows:
            for name, v in r[k].items():
                acc[name] = acc.get(name, 0) + v
        total[k] = acc
    return {"date_from": s.isoformat(), "date_to": (e - timedelta(days=1)).isoformat(), "branches": rows, "total": total}


@router.get("/finance/cashflow")
async def get_cashflow(db: DB, actor: Actor = require("finance", "view"), period: str | None = None, branch_id: int | None = None,
                       date_from: date | None = None, date_to: date | None = None) -> dict:
    return await cashflow(db, _branches(actor, "finance", "view", branch_id), *_span(period, date_from, date_to))


async def turnover(db: DB, branches: set[int] | None, period: str) -> dict:
    """The month's turnover sheet. Money: what the cash flow says. Staff: owed at the start, earned, paid, owed at the
    end (from the month the programme began to pay out). Students: lessons at the start, bought, spent, at the end."""
    s, e, a, b = month_bounds(period)
    cf = await cashflow(db, branches, s, e)
    money = [{"branch_id": r["branch_id"], "name": r["branch"], "opening": r["opening"], "debit": r["in"], "credit": r["out"], "closing": r["closing"]}
             for r in cf["branches"]]
    names = {b_.id: b_.name for b_ in await db.scalars(select(Branch))}

    # ---- staff: plus = the school owes the person ----
    acc = (await db.execute(select(Accrual.user_id, Accrual.period, func.sum(Accrual.amount)).where(
        Accrual.period >= PAYOUTS_FROM, Accrual.period <= period).group_by(Accrual.user_id, Accrual.period))).all()
    paid = (await db.execute(select(StaffPayout.user_id, StaffPayout.period, func.sum(StaffPayout.amount)).where(
        StaffPayout.period <= period, StaffPayout.cancelled_at.is_(None)).group_by(StaffPayout.user_id, StaffPayout.period))).all()
    st: dict[int, dict] = {}
    for rows, key in ((acc, "debit"), (paid, "credit")):
        for uid, per, v in rows:
            row = st.setdefault(uid, {"opening": 0, "debit": 0, "credit": 0})
            if per == period:
                row[key] += int(v)
            else:
                row["opening"] += int(v) if key == "debit" else -int(v)
    users = {u.id: u for u in await db.scalars(select(User).where(User.id.in_(st)))} if st else {}
    staff = []
    for uid, r in st.items():
        u = users.get(uid)
        if u is None or (branches is not None and not ({x.branch_id for x in u.branches} & branches)):
            continue
        if not (r["opening"] or r["debit"] or r["credit"]):
            continue
        staff.append({"user_id": uid, "name": u.full_name, "position": u.position, **r, "closing": r["opening"] + r["debit"] - r["credit"]})
    staff.sort(key=lambda x: x["name"])

    # ---- students: lessons; a minus at the end is a debt ----
    q = select(Student).where(Student.archived_at.is_(None))
    if branches is not None:
        q = q.where(Student.branch_id.in_(branches))
    studs = list(await db.scalars(q))
    ids = [x.id for x in studs]
    after = dict((await db.execute(select(BalanceEntry.student_id, func.sum(BalanceEntry.lessons_delta)).where(
        BalanceEntry.at >= b, BalanceEntry.student_id.in_(ids)).group_by(BalanceEntry.student_id))).all()) if ids else {}
    plus = func.sum(func.greatest(BalanceEntry.lessons_delta, 0))
    minus = func.sum(func.least(BalanceEntry.lessons_delta, 0))
    inside = {x[0]: (int(x[1] or 0), int(x[2] or 0)) for x in (await db.execute(
        select(BalanceEntry.student_id, plus, minus).where(BalanceEntry.at >= a, BalanceEntry.at < b, BalanceEntry.student_id.in_(ids))
        .group_by(BalanceEntry.student_id))).all()} if ids else {}
    students = []
    for x in studs:
        closing = x.lessons_left - int(after.get(x.id, 0))
        got, spent = inside.get(x.id, (0, 0))
        opening = closing - got - spent
        if not (opening or got or spent or closing):
            continue
        students.append({"student_id": x.id, "name": x.full_name, "branch": names.get(x.branch_id), "status": x.status,
                         "opening": opening, "debit": got, "credit": -spent, "closing": closing})
    students.sort(key=lambda r: (r["closing"], r["name"]))

    def tot(rows: list[dict]) -> dict:
        return {k: sum(r[k] for r in rows) for k in ("opening", "debit", "credit", "closing")}

    return {"period": period, "money": money, "money_total": tot(money), "staff": staff, "staff_total": tot(staff),
            "students": students, "students_total": tot(students),
            "debtors": sum(1 for r in students if r["closing"] < 0), "debt_lessons": -sum(r["closing"] for r in students if r["closing"] < 0)}


@router.get("/finance/turnover")
async def get_turnover(db: DB, actor: Actor = require("finance", "view"), branch_id: int | None = None,
                       period: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")) -> dict:
    return await turnover(db, _branches(actor, "finance", "view", branch_id), period or period_of(today()))


@router.get("/finance/export/cashflow.xlsx")
async def export_cashflow(db: DB, actor: Actor = require("finance", "export"), period: str | None = None, branch_id: int | None = None,
                          date_from: date | None = None, date_to: date | None = None):
    rep = await cashflow(db, _branches(actor, "finance", "export", branch_id), *_span(period, date_from, date_to))
    rows: list[list] = []
    for r in [*rep["branches"], {**rep["total"], "branch": "Итого"}]:
        rows.append([r["branch"], "Остаток на начало", r["opening"]])
        sp = r["in_split"]
        rows += [["", "Поступление: Оплата (обучение)", sp["pay"]], ["", "Поступление: Книги", sp["book"]]]
        if sp.get("other"):
            rows.append(["", "Поступление: Другое", sp["other"]])
        rows += [["", f"Способ оплаты: {k}", v] for k, v in r["in_by_method"].items()]
        rows.append(["", "Всего поступило", r["in"]])
        rows.append(["", "Возвраты ученикам", -r["refunds"]])
        rows += [["", f"Расход: {k}", -v] for k, v in r["out_by_category"].items()]
        rows.append(["", "Всего выплачено", -r["out"]])
        rows.append(["", "Остаток на конец", r["closing"]])
    await write_audit(db, actor_id=actor.id, action="finance.export", entity="cashflow", ip=actor.ip, note=f"{rep['date_from']}..{rep['date_to']}")
    await db.commit()
    return _xlsx("Движение денег", ["Филиал", "Статья", "Сумма, тг"], rows, f"cashflow-{rep['date_from']}-{rep['date_to']}.xlsx")


@router.get("/finance/export/turnover.xlsx")
async def export_turnover(db: DB, actor: Actor = require("finance", "export"), branch_id: int | None = None,
                          period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")):
    rep = await turnover(db, _branches(actor, "finance", "export", branch_id), period)
    rows: list[list] = []
    for title, key, unit in (("Деньги школы, тг", "money", ""), ("Сотрудники: зарплата, тг", "staff", ""), ("Ученики: уроки", "students", "")):
        rows.append([title, "", "", "", "", ""])
        rows += [["", r["name"], r["opening"], r["debit"], r["credit"], r["closing"]] for r in rep[key]]
        t = rep[f"{key}_total"]
        rows.append(["", "Итого", t["opening"], t["debit"], t["credit"], t["closing"]])
    await write_audit(db, actor_id=actor.id, action="finance.export", entity="turnover", ip=actor.ip, note=period)
    await db.commit()
    return _xlsx(f"Оборотка {period}", ["Раздел", "Название", "Сальдо на начало", "Приход / начислено", "Расход / выплачено", "Сальдо на конец"],
                 rows, f"turnover-{period}.xlsx")
