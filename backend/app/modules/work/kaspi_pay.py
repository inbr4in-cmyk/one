"""Paying through the branch's Kaspi Pay link from the app or the cabinet (owner, 15.12.2026).

The Kaspi link is one for the whole branch, so Kaspi alone does not tell whose payment came in. Before Kaspi opens, the
parent (or the student) types the amount; the branch admins get a task «Оплата Kaspi» at once, with who, for whom, how
much and when. Back in the app the person answers «Я оплатил» (the task is raised: check the money in Kaspi) or «Не
оплатил» (the task is closed). An admin finds the money in Kaspi and takes the payment with the usual form, prefilled
from the task; the task closes with the payment. Or he answers «Оплата не найдена» with a reason. The person is told."""
from datetime import timedelta

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.core.audit import write_audit
from app.core.deps import DB, Actor, CurrentActor, require
from app.core.errors import bad_request, not_found
from app.core.schemas import In
from app.models import Branch, Payment, Student, Task, TaskAssignee, TaskComment, User
from app.models.work import TaskStatus
from app.modules.portal.access import portal_student
from app.services import retention
from app.services.clock import local, now
from app.services.messaging import notify_user

router = APIRouter(tags=["tasks"])
KIND = "kaspi_payment"
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)
# a second tap on «Оплатить» within this time updates the same task instead of making another one
REUSE = timedelta(minutes=30)
# «Вы оплатили?» is asked back in the app only this long after Kaspi was opened
ASK_FOR = timedelta(hours=24)


def _money(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " ₸"


def _state(t: Task) -> dict:
    x = t.extra or {}
    return {"id": t.id, "student_id": t.link_id, "amount": x.get("amount"), "state": x.get("state", "opened"),
            "opened_at": t.created_at, "answered_at": x.get("answered_at"), "decision": x.get("decision"),
            "admin_text": x.get("admin_text")}


async def view(db, t: Task) -> dict:
    x = t.extra or {}
    s = await db.get(Student, t.link_id) if t.link_id else None
    who = await db.get(User, x["asked_by"]) if x.get("asked_by") else None
    return {**_state(t), "student": s.full_name if s else None, "payer": who.full_name if who else None,
            "payer_phone": who.phone if who else None, "payer_kind": who.kind if who else None, "payment_id": x.get("payment_id")}


def _mine(student_id: int, user_id: int):
    return select(Task).where(Task.auto_kind == KIND, Task.link_type == "student", Task.link_id == student_id,
                              Task.creator_id == user_id, Task.archived_at.is_(None)).order_by(Task.id.desc()).limit(1)


class StartIn(In):
    amount: int = Field(ge=100, le=5_000_000)


@router.post("/portal/students/{student_id}/kaspi-pay", status_code=201)
async def start(student_id: int, body: StartIn, db: DB, actor: CurrentActor) -> dict:
    """Called right before Kaspi opens: the task is there even if the person never comes back to confirm."""
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    branch = await db.get(Branch, s.branch_id)
    if branch is None or not branch.pay_url:
        raise bad_request("Оплата через Kaspi для этого филиала не подключена")
    t = await db.scalar(_mine(s.id, actor.id).with_for_update())
    at = local(now()).strftime("%d.%m.%Y %H:%M")
    text = f"{actor.user.full_name} перешёл(а) к оплате через Kaspi за {s.full_name}: {_money(body.amount)}, {at}. Ещё не подтвердил(а) оплату."
    if t is not None and t.status in OPEN and (t.extra or {}).get("state") == "opened" and now() - t.created_at < REUSE:
        t.extra = {**(t.extra or {}), "amount": body.amount}
        t.description = text
    else:
        who = await retention.branch_admins(db, s.branch_id)
        t = Task(title=f"Оплата Kaspi: {s.full_name}, {_money(body.amount)}"[:255], creator_id=actor.id, branch_id=s.branch_id,
                 priority="normal", status=TaskStatus.NEW, due_at=now() + timedelta(days=1), link_type="student", link_id=s.id,
                 auto_kind=KIND, extra={"student_id": s.id, "asked_by": actor.id, "amount": body.amount, "state": "opened"},
                 description=text)
        db.add(t)
        await db.flush()
        for uid in who:
            db.add(TaskAssignee(task_id=t.id, user_id=uid))
    await write_audit(db, actor_id=actor.id, action="kaspi.open", entity="task", entity_id=t.id, branch_id=s.branch_id, ip=actor.ip,
                      after={"student_id": s.id, "amount": body.amount})
    await db.commit()
    return {"pay_url": branch.pay_url, "request": _state(t)}


@router.get("/portal/students/{student_id}/kaspi-pay")
async def pending(student_id: int, db: DB, actor: CurrentActor) -> dict:
    """The last Kaspi payment this person started for this child and has not answered yet: the app asks «Вы оплатили?»."""
    s = await portal_student(db, actor, student_id, allow_blocked=True)
    t = await db.scalar(_mine(s.id, actor.id))
    ask = t is not None and t.status in OPEN and (t.extra or {}).get("state") == "opened" and now() - t.created_at < ASK_FOR
    return {"pending": _state(t) if ask else None}


class AnswerIn(In):
    paid: bool


@router.post("/portal/kaspi-pay/{task_id}/answer")
async def answer(task_id: int, body: AnswerIn, db: DB, actor: CurrentActor) -> dict:
    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.creator_id == actor.id,
                                           Task.archived_at.is_(None)).with_for_update())
    if t is None:
        raise not_found("Оплата")
    x = dict(t.extra or {})
    if x.get("state") != "opened" or t.status not in OPEN:
        return {"request": _state(t)}  # answered already (two taps, or the admin was quicker)
    s = await db.get(Student, t.link_id)
    x.update(state="paid" if body.paid else "not_paid", answered_at=now().isoformat())
    t.extra = x
    if body.paid:
        t.title = f"Проверьте оплату Kaspi: {s.full_name}, {_money(x['amount'])}"[:255]
        t.priority = "high"
        t.description = (f"{actor.user.full_name} оплатил(а) через Kaspi за {s.full_name}: {_money(x['amount'])}, "
                         f"перешёл(а) в Kaspi {local(t.created_at):%d.%m.%Y %H:%M}. Найдите поступление в Kaspi и примите оплату.")
        for uid in (await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t.id))).all():
            await notify_user(db, uid, "task", f"Новая задача: {t.title}", link=f"/tasks/{t.id}")
    else:
        t.status, t.done_at = TaskStatus.CANCELLED, now()
        db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text="Не оплатил(а): ответ в приложении"))
    await write_audit(db, actor_id=actor.id, action="kaspi.answer", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip,
                      after={"paid": body.paid})
    await db.commit()
    return {"request": _state(t)}


class ResultIn(In):
    accepted: bool
    payment_id: int | None = Field(default=None, ge=1)
    text: str | None = Field(default=None, max_length=1000)


@router.post("/tasks/{task_id}/kaspi-result")
async def result(task_id: int, body: ResultIn, db: DB, actor: Actor = require("tasks", "view")):
    """The admin found the money (the payment taken with the usual form is linked) or did not (a reason is told)."""
    from app.modules.work.router import _out, _seen

    t = await db.scalar(select(Task).where(Task.id == task_id, Task.auto_kind == KIND, Task.archived_at.is_(None),
                                           await _seen(db, actor)).with_for_update(of=Task))
    if t is None:
        raise not_found("Задача")
    if t.status not in OPEN:
        raise bad_request("Оплата уже рассмотрена")
    if not actor.is_owner and actor.id not in await retention.branch_admins(db, t.branch_id):
        raise bad_request("Оплату подтверждает администратор филиала")
    x = dict(t.extra or {})
    text = (body.text or "").strip()
    if body.accepted:
        p = await db.get(Payment, body.payment_id) if body.payment_id else None
        if p is None or p.student_id != t.link_id:
            raise bad_request("Сначала примите оплату этого ученика")
        x.update(decision="accepted", payment_id=p.id)
        line = f"Оплата принята: {_money(p.amount)}"
        title, note = "Оплата получена", f"Филиал принял оплату через Kaspi: {_money(p.amount)}. Спасибо!"
    else:
        if len(text) < 5:
            raise bad_request("Напишите, почему оплата не найдена")
        x["decision"] = "not_found"
        line, title, note = "Оплата не найдена", "Оплата через Kaspi не найдена", text
    x["admin_text"] = text or None
    t.extra, t.status, t.done_at = x, TaskStatus.DONE, now()
    db.add(TaskComment(task_id=t.id, author_id=actor.id, at=now(), text=(line + (f". {text}" if text else ""))[:4000]))
    asked = x.get("asked_by")
    if asked and await db.get(User, asked):
        await notify_user(db, asked, "payment", title, body=note, link="/portal/payments")
    await write_audit(db, actor_id=actor.id, action="task.kaspi_result", entity="task", entity_id=t.id, branch_id=t.branch_id, ip=actor.ip,
                      after={"accepted": body.accepted, "payment_id": x.get("payment_id")})
    await db.commit()
    return await _out(db, t)
