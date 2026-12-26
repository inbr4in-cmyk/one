"""What the AI bot may read and do (owner's ТЗ «Промпт и ТЗ бота One English», 20.12.2026).

Read: who is writing (new client, lead, student, parent of a student), the student's own cabinet, branches with their
addresses and Kaspi links, free places in groups for a trial. Write: the lead card, the trial booking, a task to the
manager or the branch admin, «отказался». Nothing else: no payments, no groups, no marks, no refusal stage."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (Attendance, Branch, ExternalContact, Group, GroupMember, Lead, LeadEvent, LeadStage, Lesson, Level, Room,
                        ScheduleRule, Student, StudentGuardian, Task, TaskAssignee, User)
from app.models.learning import LessonStatus
from app.models.work import TaskStatus
from app.services.clock import local, now

DAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
BOT_EVENT = {"bot": True}

TOOLS = [
    {"name": "save_client",
     "description": "Записать в карточку лида то, что клиент сообщил о себе. Вызывай после каждого нового факта. "
                    "Только то, что клиент написал сам. summary: 1–3 предложения для менеджера.",
     "input_schema": {"type": "object", "properties": {
         "name": {"type": "string"}, "for_whom": {"type": "string", "enum": ["себе", "ребёнку", "другое"]},
         "age": {"type": "string"}, "phone": {"type": "string"}, "branch": {"type": "string"},
         "goal": {"type": "string"}, "level": {"type": "string"}, "studied_before": {"type": "string"},
         "preferred_time": {"type": "string"}, "objection": {"type": "string"},
         "summary": {"type": "string"}}, "required": ["summary"]}},
    {"name": "trial_slots",
     "description": "Свободные места на бесплатный пробный урок: уроки групп филиала на ближайшие 1–3 дня, где есть места. "
                    "Возвращает lesson_id, день, время, группу, уровень. Предлагай клиенту 2 варианта из списка.",
     "input_schema": {"type": "object", "properties": {
         "branch": {"type": "string", "description": "Название филиала: Север или Янги шахар"},
         "level": {"type": "string", "description": "Уровень или его часть (Beginner, Elementary, Kids…), если известен"},
         "kids": {"type": "boolean", "description": "true, если ученик ребёнок до 12 лет"},
         "days": {"type": "integer", "description": "На сколько дней вперёд искать, 1–7, обычно 3"}},
         "required": ["branch"]}},
    {"name": "book_trial",
     "description": "Записать лида на пробный урок lesson_id из trial_slots. Только когда клиент выбрал время и известно имя.",
     "input_schema": {"type": "object", "properties": {"lesson_id": {"type": "integer"}}, "required": ["lesson_id"]}},
    {"name": "trial_request",
     "description": "Клиент выбрал время пробного урока lesson_id из trial_slots: передать менеджеру, чтобы он подтвердил и записал. "
                    "После этого скажи клиенту, что менеджер напишет в рабочее время и подтвердит запись.",
     "input_schema": {"type": "object", "properties": {"lesson_id": {"type": "integer"}}, "required": ["lesson_id"]}},
    {"name": "student_info",
     "description": "Данные из личного кабинета ученика, который пишет (или детей родителя, который пишет): группа, расписание, "
                    "ближайшие уроки, посещаемость за месяц, остаток уроков, баланс. Только для учеников и родителей.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "handoff",
     "description": "Передать вопрос менеджеру: создаёт задачу. Вызывай, если ответа нет, жалоба, возврат денег, клиент просит "
                    "человека или звонок, вопрос про конкретного учителя или оценки. Писать клиенту «передал» можно только после этого.",
     "input_schema": {"type": "object", "properties": {
         "reason": {"type": "string", "enum": ["вопрос", "жалоба", "возврат", "просит человека", "заморозка", "подумает", "другое"]},
         "text": {"type": "string", "description": "Кто пишет, о чём вопрос, как связаться"}},
         "required": ["reason", "text"]}},
    {"name": "rule_task",
     "description": "Поставить задачу по правилу школы из списка «Правила задач» (номер правила). Вызывай, когда сообщение "
                    "клиента подходит под правило. В text: кто пишет, о чём, как связаться.",
     "input_schema": {"type": "object", "properties": {"rule": {"type": "integer"}, "text": {"type": "string"}},
                      "required": ["rule", "text"]}},
    {"name": "refused",
     "description": "Клиент написал, что ему не нужно или он отказывается. После этого бот больше сам ему не пишет.",
     "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}},
]
def tools_for(cfg: dict) -> list[dict]:
    """Owner 26.12.2026: by default the bot does not book, it hands the chosen time to the manager."""
    skip = "trial_request" if cfg.get("self_book") else "book_trial"
    return [t for t in TOOLS if t["name"] != skip]


LABELS = {"name": "Имя", "for_whom": "Для кого", "age": "Возраст", "phone": "Телефон", "branch": "Филиал", "goal": "Цель",
          "level": "Уровень", "studied_before": "Учился раньше", "preferred_time": "Удобное время", "objection": "Возражение"}


class Ctx(SimpleNamespace):
    """One chat: the contact, the lead (if any), the students behind the number, what the tools did."""


async def who(db: AsyncSession, contact: ExternalContact) -> Ctx:
    lead = await db.get(Lead, contact.lead_id) if contact.lead_id else None
    students: list[Student] = []
    kind = "new"
    phone = contact.phone
    if contact.student_id:
        st = await db.get(Student, contact.student_id)
        if st:
            students.append(st)
    if phone:
        own = list(await db.scalars(select(Student).where(Student.phone == phone, Student.archived_at.is_(None))))
        kids = list(await db.scalars(select(Student).join(StudentGuardian, StudentGuardian.student_id == Student.id)
                                     .join(User, User.id == StudentGuardian.user_id)
                                     .where(User.phone == phone, Student.archived_at.is_(None))))
        for s in own + kids:
            if all(s.id != x.id for x in students):
                students.append(s)
        if kids and not own:
            kind = "parent"
        elif own:
            kind = "student"
    elif students:
        kind = "student"
    if kind == "new" and students:
        kind = "student"  # the chat is linked to a student whose phone differs (a parent's second number…)
    if kind == "new" and lead:
        kind = "lead"
    if lead and lead.student_id and not students:
        st = await db.get(Student, lead.student_id)
        if st:
            students, kind = [st], "student"
    return Ctx(contact=contact, lead=lead, students=students, kind=kind, booked=None, tasks=[], data={}, summary=None, refused=False)


async def branches(db: AsyncSession) -> list[Branch]:
    return list(await db.scalars(select(Branch).where(Branch.archived_at.is_(None)).order_by(Branch.id)))


def _branch(name: str | None, bs: list[Branch]) -> Branch | None:
    n = (name or "").lower().replace("ё", "е")
    for b in bs:
        if n and (n in b.name.lower() or b.name.lower().split()[0] in n):
            return b
    return None


async def context_text(db: AsyncSession, ctx: Ctx) -> str:
    bs = await branches(db)
    lines = ["Филиалы:"]
    for b in bs:
        lines.append(f"- {b.name}: адрес {b.address or '—'}; телефон {b.phone or '—'}; часы {b.hours or '—'}; "
                     f"ссылка Kaspi для оплаты: {b.pay_url or 'нет'}")
    who_ = {"new": "новый человек, в базе его нет", "lead": "лид (уже писал или оставлял заявку)",
            "student": "ученик школы", "parent": "родитель ученика школы"}[ctx.kind]
    lines.append(f"Кто пишет: {who_}. Канал: {ctx.contact.channel}.")
    from app.services import bot

    rules = (await bot.config(db)).get("task_rules") or []
    if rules:
        lines.append("Правила задач (rule_task): " + "; ".join(f"{i}) если {r.get('when')} — задача {TO.get(r.get('to'), '')}"
                                                              for i, r in enumerate(rules, 1)))
    if ctx.students:
        lines.append("Ученики по этому номеру: " + ", ".join(
            f"{s.full_name} (филиал {next((b.name for b in bs if b.id == s.branch_id), '—')})" for s in ctx.students))
    if ctx.lead:
        st = await db.get(LeadStage, ctx.lead.stage_id)
        lines.append(f"Карточка лида: имя {ctx.lead.full_name}; этап {st.name if st else '—'}; "
                     f"филиал в карточке {next((b.name for b in bs if b.id == ctx.lead.branch_id), 'не выбран')} (это не выбор клиента: "
                     f"пока клиент сам не назвал филиал, спроси его); телефон {'есть' if ctx.lead.phone else 'нет'}.")
        if ctx.lead.trial_lesson_id:
            ls = await db.get(Lesson, ctx.lead.trial_lesson_id)
            if ls:
                lines.append(f"Уже записан на пробный: {local(ls.starts_at):%d.%m %H:%M}.")
    return "\n".join(lines)


# ---------- tools ----------
async def seats(db: AsyncSession, lesson: Lesson, group: Group, lead_id: int | None) -> int:
    """Free places for a trial visitor, counted the same way as the manager's booking in CRM (room and group capacity,
    members and other trial visitors; the lead itself is not counted twice)."""
    members = await db.scalar(select(func.count()).select_from(GroupMember).where(
        GroupMember.group_id == group.id, GroupMember.left_on.is_(None))) or 0
    q = select(func.count()).select_from(Lead).where(Lead.trial_lesson_id == lesson.id)
    if lead_id:
        q = q.where(Lead.id != lead_id)
    trials = await db.scalar(q) or 0
    room = await db.get(Room, lesson.room_id) if lesson.room_id else None
    cap = min(group.capacity or 99, room.capacity if room and room.capacity else 99)
    return cap - members - trials


async def trial_slots(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    bs = await branches(db)
    b = _branch(inp.get("branch"), bs)
    if b is None:  # owner 26.12.2026: the client chooses the branch first, the bot never picks it for him
        return "Сначала спроси клиента, какой филиал ему удобнее: " + " или ".join(f"{x.name} ({x.address or '—'})" for x in bs)
    days = min(max(int(inp.get("days") or 3), 1), 7)
    t = now()
    from app.services import plan as plan_svc

    q = (select(Lesson, Group, Level).join(Group, Group.id == Lesson.group_id).outerjoin(Level, Level.id == Group.level_id)
         .where(Lesson.branch_id == b.id, Lesson.status == LessonStatus.PLANNED, Lesson.starts_at >= t + timedelta(hours=2),
                Lesson.starts_at < t + timedelta(days=days + 1), Lesson.is_support.is_(False), Group.kind == "group",
                Group.status == "active").order_by(Lesson.starts_at))
    rows = (await db.execute(q)).all()
    lvl = (inp.get("level") or "").lower().strip()
    kids = inp.get("kids")
    blocked = await plan_svc.test_day(db, [r[0] for r in rows]) if rows else {}
    out = []
    for lesson, group, level in rows:
        if lesson.id in blocked:
            continue
        if lvl and level and lvl not in level.name.lower() and lvl not in (level.code or "").lower():
            continue
        if kids is not None and level is not None and bool(level.is_kids) != bool(kids):
            continue
        free = await seats(db, lesson, group, ctx.lead.id if ctx.lead else None)
        if free < 1:
            continue
        lt = local(lesson.starts_at)
        out.append(f"lesson_id={lesson.id}: {DAYS[lt.weekday()]} {lt:%d.%m} {lt:%H:%M}, группа {group.name}, "
                   f"уровень {level.name if level else '—'}, свободно {free}")
        if len(out) >= 12:
            break
    if not out:
        return f"В филиале {b.name} на ближайшие {days} дн. свободных мест нет. Предложи другой день или передай менеджеру."
    return f"Филиал {b.name}:\n" + "\n".join(out)


async def book_trial(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    from app.modules.crm.router import _book_trial
    from app.modules.crm.service import set_branch

    lead = ctx.lead
    if lead is None:
        return "Записать нельзя: это не лид (ученик или родитель). Передай вопрос менеджеру."
    lesson = await db.get(Lesson, int(inp.get("lesson_id") or 0))
    group = await db.get(Group, lesson.group_id) if lesson and lesson.group_id else None
    if lesson is None or group is None or lesson.status != LessonStatus.PLANNED or lesson.starts_at < now() + timedelta(hours=1):
        return "Этого урока нет или он уже прошёл. Возьми время из trial_slots."
    # the same checks as trial_slots, on this one lesson (24–25.12: the list was cut at 12 lines and the chosen lesson
    # looked «full» although it had places)
    from app.services import plan as plan_svc

    if (await plan_svc.test_day(db, [lesson])).get(lesson.id):
        return "У этой группы в этот день тест, пробный нельзя. Предложи другое время из trial_slots."
    if await seats(db, lesson, group, lead.id) < 1:
        return "На этот урок мест уже нет. Предложи другое время из trial_slots."
    if lead.branch_id != lesson.branch_id:
        await set_branch(db, lead, lesson.branch_id, None)
    try:
        # a «таргет» lead without its campaign is booked anyway; the manager adds the campaign later
        await _book_trial(db, SimpleNamespace(id=None, ip=None), lead, lesson, False, campaign=False)
    except Exception as e:
        return f"Записать не получилось: {getattr(e, 'detail', None) or type(e).__name__}. Не пиши клиенту, что он записан; передай менеджеру."
    ctx.booked = lesson
    b = await db.get(Branch, lesson.branch_id)
    lt = local(lesson.starts_at)
    from app.services.retention import branch_admins

    await task(db, ctx, f"Пробный: {lead.full_name}, {lt:%d.%m %H:%M}",
               f"Бот записал на пробный: {lt:%d.%m %H:%M}, группа {group.name if group else '—'}, филиал {b.name}. Встретить клиента.",
               await branch_admins(db, lesson.branch_id), lesson.branch_id, due=lesson.starts_at - timedelta(hours=1))
    return f"Записан: {DAYS[lt.weekday()]} {lt:%d.%m} в {lt:%H:%M}, филиал {b.name}, адрес {b.address or '—'}. Администратору поставлена задача."


async def trial_request(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    lead = ctx.lead
    if lead is None:
        return "Это не лид (ученик или родитель): передай вопрос через handoff."
    lesson = await db.get(Lesson, int(inp.get("lesson_id") or 0))
    group = await db.get(Group, lesson.group_id) if lesson and lesson.group_id else None
    if lesson is None or group is None or lesson.status != LessonStatus.PLANNED or lesson.starts_at < now() + timedelta(hours=1):
        return "Этого урока нет или он уже прошёл. Возьми время из trial_slots."
    b = await db.get(Branch, lesson.branch_id)
    lt = local(lesson.starts_at)
    free = await seats(db, lesson, group, lead.id)
    ctx.requested = lesson
    db.add(LeadEvent(lead_id=lead.id, at=now(), kind="note", actor_id=None, meta={**BOT_EVENT, "trial_request": lesson.id},
                     text=f"Бот: клиент выбрал пробный {lt:%d.%m %H:%M}, группа {group.name}, филиал {b.name}"))
    await task(db, ctx, f"Записать на пробный: {lead.full_name}, {lt:%d.%m %H:%M}",
               f"Клиент выбрал пробный урок: {DAYS[lt.weekday()]} {lt:%d.%m} в {lt:%H:%M}, группа {group.name}, филиал {b.name} "
               f"(свободно {max(free, 0)}). Подтвердите клиенту и запишите в карточке лида.", await responsible(db, ctx), lesson.branch_id)
    return "Передано менеджеру. Скажи клиенту, что менеджер напишет в рабочее время и подтвердит запись. Не пиши, что он записан."


async def student_info(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    if not ctx.students:
        return "Этот номер не принадлежит ученику или родителю."
    t = now()
    lt = local(t)
    month0 = lt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    out = []
    for s in ctx.students[:4]:
        groups = list(await db.scalars(select(Group).join(GroupMember, GroupMember.group_id == Group.id).where(
            GroupMember.student_id == s.id, GroupMember.left_on.is_(None))))
        rules = []
        for g in groups:
            for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id, ScheduleRule.valid_to.is_(None))):
                rules.append(f"{g.name}: {', '.join(DAYS[d] for d in r.weekdays)} {r.start_time:%H:%M}–{r.end_time:%H:%M}")
        nxt = list(await db.scalars(select(Lesson).where(Lesson.group_id.in_([g.id for g in groups] or [-1]), Lesson.starts_at >= t,
                                                         Lesson.status == LessonStatus.PLANNED).order_by(Lesson.starts_at).limit(3)))
        att = dict((await db.execute(select(Attendance.status, func.count()).join(Lesson, Lesson.id == Attendance.lesson_id).where(
            Attendance.student_id == s.id, Lesson.starts_at >= month0).group_by(Attendance.status))).all())
        out.append(f"{s.full_name}: статус {s.status}; группы: {'; '.join(rules) or (', '.join(g.name for g in groups) or 'нет')}; "
                   f"ближайшие уроки: {', '.join(f'{local(x.starts_at):%d.%m %H:%M}' for x in nxt) or 'нет'}; "
                   f"посещаемость за месяц: {', '.join(f'{k} {v}' for k, v in att.items()) or 'нет отметок'}; "
                   f"осталось оплаченных уроков: {s.lessons_left}; денежный баланс: {int(s.money_balance or 0)} ₸")
    return "\n".join(out)


async def handoff(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    text = (inp.get("text") or "").strip()[:1500] or "Клиент написал в нерабочее время"
    reason = inp.get("reason") or "вопрос"
    who_ = await responsible(db, ctx)
    name = ctx.lead.full_name if ctx.lead else (ctx.students[0].full_name if ctx.students else (ctx.contact.display_name or "клиент"))
    branch = ctx.lead.branch_id if ctx.lead else (ctx.students[0].branch_id if ctx.students else None)
    await task(db, ctx, f"Бот: {reason} — {name}"[:255], text, who_, branch)
    return "Задача создана, менеджер свяжется в рабочее время."


async def refused(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    ctx.refused = True
    if ctx.lead:
        db.add(LeadEvent(lead_id=ctx.lead.id, at=now(), kind="note", actor_id=None, meta={**BOT_EVENT, "refused": True},
                         text=f"Отказался, бот не пишет: {(inp.get('reason') or '')[:200]}"))
        await task(db, ctx, f"Бот: клиент отказался — {ctx.lead.full_name}"[:255],
                   f"Клиент написал, что ему не нужно: {(inp.get('reason') or '')[:500]}. Бот больше сам не пишет.",
                   await responsible(db, ctx), ctx.lead.branch_id)
    return "Отмечено. Попрощайся одним вежливым сообщением."


TO = {"teacher": "учителю ученика", "admin": "администратору филиала", "manager": "менеджеру", "methodist": "методисту"}


async def rule_task(db: AsyncSession, ctx: Ctx, inp: dict) -> str:
    from app.services import bot
    from app.services.retention import branch_admins, methodists

    rules = (await bot.config(db)).get("task_rules") or []
    i = int(inp.get("rule") or 0) - 1
    if not 0 <= i < len(rules):
        return "Нет такого правила"
    rule = rules[i]
    branch = ctx.students[0].branch_id if ctx.students else (ctx.lead.branch_id if ctx.lead else None)
    who_: list[int] = []
    if rule.get("to") == "teacher" and ctx.students:
        who_ = list(await db.scalars(select(Group.teacher_id).join(GroupMember, GroupMember.group_id == Group.id).where(
            GroupMember.student_id.in_([s.id for s in ctx.students]), GroupMember.left_on.is_(None))))
    elif rule.get("to") == "admin":
        who_ = await branch_admins(db, branch)
    elif rule.get("to") == "methodist":
        who_ = await methodists(db, branch)
    if not who_:
        who_ = await responsible(db, ctx)
    name = ctx.students[0].full_name if ctx.students else (ctx.lead.full_name if ctx.lead else (ctx.contact.display_name or "клиент"))
    await task(db, ctx, f"Бот: {rule.get('when', '')[:80]} — {name}", (inp.get("text") or "").strip()[:1500] or rule.get("when", ""),
               who_, branch)
    return f"Задача поставлена {TO.get(rule.get('to'), '')}."


async def responsible(db: AsyncSession, ctx: Ctx) -> list[int]:
    """Students and parents: the admin of the student's branch. Leads: the lead's manager, else the branch's sales."""
    from app.modules.crm.service import sales_managers
    from app.services.retention import branch_admins

    if ctx.kind in ("student", "parent") and ctx.students:
        return await branch_admins(db, ctx.students[0].branch_id)
    if ctx.lead and ctx.lead.assignee_id:
        return [ctx.lead.assignee_id]
    branch = ctx.lead.branch_id if ctx.lead else None
    return (await sales_managers(db, branch))[:3] or await branch_admins(db, branch)


async def task(db: AsyncSession, ctx: Ctx, title: str, body: str, who_: list[int], branch_id: int | None,
               due: datetime | None = None) -> Task | None:
    from app.modules.compliance.router import owner_ids
    from app.services.messaging import notify_user

    owners = sorted(await owner_ids(db))
    who_ = list(dict.fromkeys(who_ or owners))
    if not who_:
        return None
    from app.services import bot

    cfg = await bot.config(db)
    lead = ctx.lead
    same = await open_task(db, lead.id if lead else None, ctx.contact.id, who_)
    if same is not None:  # owner 26.12.2026: one open task per client, the new request is added to it
        same.description = (f"{same.description or ''}\n\n{local(now()):%d.%m %H:%M} {title}: {body}")[:4000]
        ctx.tasks.append(same.id)
        return same
    due = due or (bot.next_open(cfg, now()) + timedelta(hours=1))
    t = Task(title=title[:255], description=body[:4000], creator_id=owners[0] if owners else who_[0], branch_id=branch_id,
             priority="high", status=TaskStatus.NEW, due_at=due, link_type="lead" if lead else None,
             link_id=lead.id if lead else None, auto_kind="bot", extra={"conversation_contact": ctx.contact.id})
    db.add(t)
    await db.flush()
    for uid in who_:
        db.add(TaskAssignee(task_id=t.id, user_id=uid))
        await notify_user(db, uid, "task", f"Новая задача: {t.title}", link=f"/tasks/{t.id}")
    ctx.tasks.append(t.id)
    return t


async def open_task(db: AsyncSession, lead_id: int | None, contact_id: int | None, who_: list[int]) -> Task | None:
    """An open task of the bot for the same client and the same people (handoff twice, handoff and the morning summary)."""
    if lead_id:
        q = select(Task).where(Task.link_type == "lead", Task.link_id == lead_id)
    elif contact_id:
        q = select(Task).where(Task.extra["conversation_contact"].astext == str(contact_id))
    else:
        return None
    q = q.where(Task.auto_kind == "bot", Task.status.in_((TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)))
    if who_:
        q = q.where(Task.id.in_(select(TaskAssignee.task_id).where(TaskAssignee.user_id.in_(who_))))
    return await db.scalar(q.order_by(Task.id.desc()).limit(1))


RUN = {"rule_task": rule_task, "trial_slots": trial_slots, "book_trial": book_trial, "trial_request": trial_request, "student_info": student_info, "handoff": handoff, "refused": refused}


async def run(db: AsyncSession, ctx: Ctx, name: str, inp: dict) -> str:
    if name == "save_client":
        for k in LABELS:
            v = inp.get(k)
            if isinstance(v, str) and v.strip():
                ctx.data[k] = v.strip()[:300]
        if isinstance(inp.get("summary"), str) and inp["summary"].strip():
            ctx.summary = inp["summary"].strip()[:1500]
        return "Сохранено"
    fn = RUN.get(name)
    if fn is None:
        return "Нет такого действия"
    if name == "book_trial" and not getattr(ctx, "self_book", True):
        return "Записывать сам бот не может: вызови trial_request."
    if name in ("book_trial", "trial_request") and ctx.kind in ("student", "parent"):
        return "Ученикам и родителям бот не записывает на пробный."
    try:
        async with db.begin_nested():
            return await fn(db, ctx, inp)
    except Exception as e:
        return f"Не получилось ({type(e).__name__}). Передай вопрос менеджеру."
