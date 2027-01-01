"""Background jobs. Run `python -m app.jobs loop` as a separate process next to the API.

`minutely` — attendance reminders, stale-lead alerts, WhatsApp retries.
`nightly`  — lesson generation horizon, «Ушёл» after N days → return funnel, non-payment access block.
Every job is idempotent: running it twice sends nothing twice.
"""

import asyncio
import logging
import sys
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.db import SessionLocal
from app.core.kv import get_kv
from app.models import (
    Attendance, BalanceEntry, Complaint, Expense, Freeze, Group, GroupMember, Lead, LeadEvent, LeadStage, Lesson, Student, Task,
    TaskAssignee,
)
from app.models.learning import AttendanceStatus
from app.models.work import TaskStatus
from app.models.learning import LessonStatus, StudentStatus
from app.modules.academics.schedule import extend_all
from app.modules.crm.service import create_lead, crm_people
from app.services.clock import at_local, end_of_local_day, local, now, period_of, today
from app.services import bookpay, retention
from app.services.coins import award_auto
from app.services.messaging import notify_user, retry_failed
from app.services.values import setting

log = logging.getLogger("jobs")
DAY = 86400


async def once(key: str, ttl: int = 7 * DAY) -> bool:
    """True the first time a key is seen within ttl."""
    kv = get_kv()
    if await kv.get(f"once:{key}"):
        return False
    await kv.set(f"once:{key}", "1", ttl)
    return True


# ---------- minutely ----------
async def attendance_reminders(db: AsyncSession) -> int:
    """ТЗ 6: teacher is reminded N min after the lesson; admins are alerted if it's still unmarked later."""
    remind = int(await setting(db, "attendance_reminder_min"))
    alert = int(await setting(db, "attendance_admin_alert_min"))
    t = now()
    rows = await db.scalars(select(Lesson).where(
        Lesson.status == LessonStatus.PLANNED, Lesson.attendance_marked_at.is_(None),
        Lesson.ends_at <= t - timedelta(minutes=remind), Lesson.ends_at > t - timedelta(days=1),
        # a finished group keeps no attendance: nobody is reminded about its lessons
        or_(Lesson.group_id.is_(None), Lesson.group_id.not_in(select(Group.id).where(Group.archived_at.is_not(None))))))
    sent = 0
    for lesson in rows:
        teacher = lesson.actual_teacher_id or lesson.teacher_id
        when = local(lesson.starts_at).strftime("%d.%m %H:%M")
        if await once(f"att-remind:{lesson.id}"):
            await notify_user(db, teacher, "attendance", "Отметьте посещаемость", body=f"Урок {when} ещё не отмечен",
                              link=f"/lessons/{lesson.id}")
            sent += 1
        if lesson.ends_at <= t - timedelta(minutes=alert) and await once(f"att-alert:{lesson.id}"):
            for uid in await crm_people(db, lesson.branch_id, "attendance", "edit_past"):
                if uid != teacher:
                    await notify_user(db, uid, "attendance", "Посещаемость не отмечена",
                                      body=f"Урок {when}: учитель не отметил посещаемость", link=f"/lessons/{lesson.id}")
                    sent += 1
    return sent


async def stale_leads(db: AsyncSession) -> int:
    """A lead sitting in a stage longer than the stage allows (ТЗ 9: new lead → 1 h) pings its manager once per stage."""
    t = now()
    rows = (await db.execute(
        select(Lead, LeadStage).join(LeadStage, LeadStage.id == Lead.stage_id).where(
            Lead.archived_at.is_(None), LeadStage.is_won.is_(False), LeadStage.is_lost.is_(False), LeadStage.code != "old",
            LeadStage.stale_after_hours.is_not(None),
            Lead.stage_changed_at < t - func.make_interval(0, 0, 0, 0, LeadStage.stale_after_hours),
            or_(Lead.last_activity_at.is_(None),
                Lead.last_activity_at < t - func.make_interval(0, 0, 0, 0, LeadStage.stale_after_hours)))
        .limit(500)
    )).all()
    sent = 0
    for lead, stage in rows:
        if not await once(f"stale:{lead.id}:{stage.id}:{int(lead.stage_changed_at.timestamp())}"):
            continue
        targets = [lead.assignee_id] if lead.assignee_id else await crm_people(db, lead.branch_id, "crm")
        for uid in targets:
            await notify_user(db, uid, "lead_stale", f"Лид ждёт: {lead.full_name}",
                              body=f"«{stage.name}» дольше {stage.stale_after_hours} ч", link=f"/crm/leads/{lead.id}")
            sent += 1
    return sent


def _day_time(t: datetime) -> bool:
    return 9 <= local(t).hour < 21  # nobody is pinged about idle leads at night


async def trial_reminders(db: AsyncSession, t: datetime) -> int:
    """Owner, 11.12.2026: fewer people must miss the trial. N hours before it the responsible manager is reminded on
    the screen (nothing goes to the client in WhatsApp: the school never writes first). Booked later than that: nothing."""
    from app.models import Group, User
    from app.services import crm

    hours = int(await setting(db, "trial_remind_hours") or 0)
    booked = await crm.stage_by_code(db, "main", "trial_booked")
    if not hours or booked is None:
        return 0
    rows = (await db.execute(select(Lead, Lesson).join(Lesson, Lesson.id == Lead.trial_lesson_id).where(
        Lead.stage_id == booked.id, Lead.archived_at.is_(None), Lesson.status != LessonStatus.CANCELLED,
        Lesson.starts_at <= t + timedelta(hours=hours), Lesson.starts_at > t + timedelta(hours=1)))).all()
    n = 0
    for lead, lesson in rows:
        if not await once(f"trial-remind:{lead.id}:{lesson.id}", 2 * DAY):
            continue
        at = await db.scalar(select(func.max(LeadEvent.at)).where(LeadEvent.lead_id == lead.id, LeadEvent.kind == "trial"))
        if max(at or lead.stage_changed_at, lead.stage_changed_at) > lesson.starts_at - timedelta(hours=hours):
            continue  # booked when less than N hours were left
        when = local(lesson.starts_at).strftime("%H:%M")
        group = await db.get(Group, lesson.group_id) if lesson.group_id else None
        teacher = await db.get(User, lesson.teacher_id) if lesson.teacher_id else None
        about = ", ".join(x for x in (group.name if group else None, teacher.full_name if teacher else None) if x)
        for uid in [lead.assignee_id] if lead.assignee_id else await crm_people(db, lead.branch_id, "crm"):
            await crm.alert(db, uid, "lead", f"Пробный в {when}: {lead.full_name}",
                            body=f"{about + '. ' if about else ''}Напомните клиенту, чтобы он пришёл", link=f"/crm/leads/{lead.id}")
        # Owner, 15.12.2026: the school never writes first in WhatsApp, so the client is not messaged; the manager calls.
        db.add(LeadEvent(lead_id=lead.id, at=t, kind="trial", actor_id=None, meta={"lesson_id": lesson.id, "remind": True},
                         text=f"Напоминание о пробном в {when}"))
        n += 1
    return n


async def assign_leads(db: AsyncSession, commit: bool) -> dict:
    """Open leads with nobody responsible (or with a dismissed employee) go to the sales managers in turn."""
    from app.models import Branch, User
    from app.modules.crm.service import sales_managers
    from app.services import crm

    t = now()
    gone = select(User.id).where(or_(User.is_active.is_(False), User.archived_at.is_not(None)))
    leads = list(await db.scalars(select(Lead).join(LeadStage, LeadStage.id == Lead.stage_id).where(
        Lead.archived_at.is_(None), LeadStage.is_won.is_(False), LeadStage.is_lost.is_(False), LeadStage.code != crm.OLD,
        or_(Lead.assignee_id.is_(None), Lead.assignee_id.in_(gone))).order_by(Lead.id)))
    turn: dict[int | None, int] = {}
    got: dict[int, list[Lead]] = {}
    skipped = 0
    for lead in leads:
        ids = await sales_managers(db, lead.branch_id)
        if not ids:
            skipped += 1
            continue
        i = turn.get(lead.branch_id, 0)
        turn[lead.branch_id] = i + 1
        got.setdefault(ids[i % len(ids)], []).append(lead)
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(got)))).all()) if got else {}
    branches = dict((await db.execute(select(Branch.id, Branch.name))).all())
    out = {"leads": len(leads), "skipped_no_manager": skipped, "commit": commit,
           "by_manager": {names[u]: len(x) for u, x in got.items()},
           "by_branch": {branches.get(b, "без филиала"): n for b, n in turn.items()}}
    if not commit:
        return out
    for uid, mine in got.items():
        for lead in mine:
            lead.assignee_id, lead.free_since = uid, None
            db.add(LeadEvent(lead_id=lead.id, at=t, kind="note", actor_id=None, meta={"assignee_id": uid, "turn": True},
                             text=f"Ответственный: {names[uid]} (распределение лидов без ответственного)"))
        await crm.alert(db, uid, "lead", f"Вам переданы лиды: {len(mine)}", body="У них не было ответственного", link="/crm")
    await db.commit()
    return out


async def lead_control(db: AsyncSession) -> dict:
    """Owner's rules 21.11.2026. (1) The client did not come to the trial: the responsible manager is told at once and
    has the stage's hours to get in touch. (2) A deadline missed on any timed stage: the lead becomes free, every
    manager of the branch sees it and is told; who works it first becomes responsible. (3) A lead with no note and no
    task for N hours: its manager is told to work it."""
    from app.models import Attendance
    from app.models.learning import AttendanceStatus
    from app.services import crm

    t = now()
    out = {"noshow": 0, "freed": 0, "idle": 0}
    booked = await crm.stage_by_code(db, "main", "trial_booked")
    if booked and booked.work_hours:
        rows = (await db.execute(select(Lead, Lesson).join(Lesson, Lesson.id == Lead.trial_lesson_id).where(
            Lead.stage_id == booked.id, Lead.archived_at.is_(None), Lead.work_due_at.is_(None), Lead.free_since.is_(None),
            Lesson.ends_at <= t, Lesson.ends_at > t - timedelta(days=2), Lesson.status != LessonStatus.CANCELLED))).all()
        for lead, lesson in rows:
            att = await db.scalar(select(Attendance.status).where(Attendance.lesson_id == lesson.id, Attendance.lead_id == lead.id))
            if att in (AttendanceStatus.PRESENT, AttendanceStatus.LATE):
                continue
            if att is None and lesson.attendance_marked_at is None and lesson.ends_at > t - timedelta(hours=1):
                continue  # the teacher has an hour to mark who came
            if not await once(f"noshow:{lead.id}:{lesson.id}"):
                continue
            when = local(lesson.starts_at).strftime("%d.%m %H:%M")
            lead.work_due_at = t + timedelta(hours=booked.work_hours)
            db.add(LeadEvent(lead_id=lead.id, at=t, kind="trial", text=f"Не пришёл на пробный {when}", actor_id=None,
                             meta={"lesson_id": lesson.id, "noshow": True}))
            for uid in [lead.assignee_id] if lead.assignee_id else await crm_people(db, lead.branch_id, "crm"):
                await crm.alert(db, uid, "lead", f"{lead.full_name} не пришёл на пробный",
                                body="Свяжитесь с клиентом: узнайте причину, запишите на другой день и оставьте заметку",
                                link=f"/crm/leads/{lead.id}")
            out["noshow"] += 1
    rows = (await db.execute(select(Lead, LeadStage).join(LeadStage, LeadStage.id == Lead.stage_id).where(
        Lead.archived_at.is_(None), Lead.free_since.is_(None), Lead.work_due_at <= t,
        LeadStage.is_won.is_(False), LeadStage.is_lost.is_(False), LeadStage.code != crm.OLD).limit(200))).all()
    for lead, stage in rows:
        lead.free_since, lead.work_due_at = t, None
        db.add(LeadEvent(lead_id=lead.id, at=t, kind="note", actor_id=None, meta={"free": True},
                         text=f"Лид свободен: на этапе «{stage.name}» с ним не поработали вовремя"))
        for uid in await crm_people(db, lead.branch_id, "crm"):
            await crm.alert(db, uid, "lead", f"Свободный лид: {lead.full_name}",
                            body=f"«{stage.name}». Кто первым поработает с лидом, тот станет ответственным",
                            link=f"/crm/leads/{lead.id}")
        out["freed"] += 1
    # Owner, 11.12.2026: a free lead waits 15 minutes for somebody to take it. Nobody did: it stays with its manager.
    from app.models import User

    back = (await db.execute(select(Lead, User).join(User, User.id == Lead.assignee_id).where(
        Lead.archived_at.is_(None), Lead.free_since <= t - timedelta(minutes=crm.FREE_MINUTES),
        User.is_active.is_(True), User.archived_at.is_(None)).limit(300))).all()
    out["returned"] = len(back)
    mine: dict[int, list[Lead]] = {}
    for lead, who in back:
        lead.free_since = None
        db.add(LeadEvent(lead_id=lead.id, at=t, kind="note", actor_id=None, meta={"free_back": True},
                         text=f"Свободный лид никто не взял за {crm.FREE_MINUTES} минут: остаётся у {who.full_name}"))
        mine.setdefault(who.id, []).append(lead)
    for uid, leads_ in mine.items():
        if len(leads_) > 3:
            await crm.alert(db, uid, "lead_stale", f"Лиды остались у вас: {len(leads_)}", body="Их никто не взял. Поработайте с ними", link="/crm")
            continue
        for lead in leads_:
            await crm.alert(db, uid, "lead_stale", f"Лид остался у вас: {lead.full_name}", body="Его никто не взял. Поработайте с лидом",
                            link=f"/crm/leads/{lead.id}")
    out["trial_remind"] = await trial_reminders(db, t)
    # (4) Paid an hour ago and still in no group: the branch admin is told on the screen, then once a day for a week.
    from app.services import retention

    paid = await crm.stage_by_code(db, "main", "paid")
    out["paid_no_group"] = 0
    if paid:
        in_group = select(GroupMember.id).where(GroupMember.student_id == Lead.student_id, GroupMember.left_on.is_(None)).exists()
        waiting = list(await db.scalars(select(Lead).where(
            Lead.stage_id == paid.id, Lead.archived_at.is_(None), Lead.stage_changed_at <= t - timedelta(hours=1),
            Lead.stage_changed_at > t - timedelta(days=7), ~in_group).limit(200)))
        for lead in waiting:
            if lead.student_id:
                st = await db.get(Student, lead.student_id)
                if st is None or st.archived_at is not None or st.status in (StudentStatus.LEFT, StudentStatus.FINISHED):
                    continue
            if not await once(f"paid-no-group:{lead.id}:{local(t).date()}", 2 * DAY):
                continue
            link = f"/students/{lead.student_id}" if lead.student_id else f"/crm/leads/{lead.id}"
            for uid in await retention.branch_admins(db, lead.branch_id):
                # kind «group»: putting a paid student into a group is the admin's own work, not a lead notice
                await crm.alert(db, uid, "group", f"{lead.full_name} оплатил, но ещё не в группе",
                                body="Добавьте ученика в группу" if lead.student_id else "Создайте карточку ученика и добавьте в группу",
                                link=link)
            out["paid_no_group"] += 1
    hours = int(await setting(db, "lead_idle_hours") or 0)
    if hours and _day_time(t):
        has_note = select(LeadEvent.id).where(LeadEvent.lead_id == Lead.id, crm.manual_event()).exists()
        has_task = select(Task.id).where(Task.link_type == "lead", Task.link_id == Lead.id, Task.archived_at.is_(None),
                                         Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED))).exists()
        leads = list(await db.scalars(select(Lead).join(LeadStage, LeadStage.id == Lead.stage_id).where(
            Lead.archived_at.is_(None), Lead.free_since.is_(None), LeadStage.is_won.is_(False), LeadStage.is_lost.is_(False), LeadStage.code != crm.OLD,
            Lead.created_at < t - timedelta(hours=hours), Lead.stage_changed_at < t - timedelta(hours=hours),
            ~has_note, ~has_task).order_by(Lead.id).limit(300)))
        per_user: dict[int, list[Lead]] = {}
        for lead in leads:
            if not await once(f"lead-idle:{lead.id}", 30 * DAY):
                continue
            for uid in [lead.assignee_id] if lead.assignee_id else await crm_people(db, lead.branch_id, "crm"):
                per_user.setdefault(uid, []).append(lead)
            out["idle"] += 1
        for uid, mine in per_user.items():
            if len(mine) > 3:  # a long list comes as one line, not as a flood
                await crm.alert(db, uid, "lead_stale", f"Лиды без заметки и задачи: {len(mine)}",
                                body="Поработайте с этими лидами и оставьте заметку", link="/crm")
                continue
            for lead in mine:
                await crm.alert(db, uid, "lead_stale", f"Поработайте с лидом: {lead.full_name}",
                                body=f"Больше {hours} ч без заметки и задачи", link=f"/crm/leads/{lead.id}")
    return out


async def overdue_tasks(db: AsyncSession) -> int:
    rows = await db.scalars(select(Task).where(
        Task.archived_at.is_(None), Task.due_at < now(), Task.due_at > now() - timedelta(days=7),
        Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED, TaskStatus.REVIEW))))
    sent = 0
    for t in rows:
        if not await once(f"task-overdue:{t.id}:{int(t.due_at.timestamp())}"):
            continue
        # a task the program made itself has no real author: only the people it is given to are told
        for uid in set(await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t.id))) | ({t.creator_id} if not t.auto_kind else set()):
            await notify_user(db, uid, "task", f"Просрочена задача: {t.title}", link=f"/tasks/{t.id}")
            sent += 1
    return sent


async def complaint_deadlines(db: AsyncSession) -> int:
    """24 h to acknowledge, then the answer deadline: handlers are pinged once for each breach."""
    t = now()
    rows = await db.scalars(select(Complaint).where(Complaint.status.not_in(("answered", "closed")), or_(
        and_(Complaint.acknowledged_at.is_(None), Complaint.created_at < t - timedelta(hours=24)), Complaint.due_at < t)))
    sent = 0
    for c in rows:
        kind = "ack" if c.acknowledged_at is None and c.due_at >= t else "due"
        if not await once(f"complaint:{c.id}:{kind}:{int(c.due_at.timestamp())}", 30 * DAY):
            continue
        targets = await crm_people(db, c.branch_id, "complaints", "answer") if c.branch_id else []
        for uid in set(targets) - {c.against_user_id}:
            await notify_user(db, uid, "complaint", ("Жалоба без подтверждения 24 ч" if kind == "ack" else "Просрочен ответ на жалобу")
                              + f": {c.subject}", link=f"/complaints/{c.id}")
            sent += 1
    return sent


async def birthdays(db: AsyncSession) -> int:
    """09:00 school time, once a day (owner, 25.11.2026): each branch admin is told whose birthday is today, so that
    nobody is forgotten. Frozen students and those who left are included; archived cards are not."""
    from app.services import crm, retention

    t = local(now())
    if not 9 <= t.hour < 21 or not await once(f"birthdays:{t.date()}", 2 * DAY):
        return 0
    d = t.date()
    days = [(d.month, d.day)]
    if (d.month, d.day) == (2, 28) and (d + timedelta(days=1)).month == 3:
        days.append((2, 29))  # born on 29 February: congratulated on the 28th in a common year
    rows = list(await db.scalars(select(Student).where(
        Student.archived_at.is_(None), Student.birth_date.is_not(None),
        Student.status.in_((StudentStatus.ACTIVE, StudentStatus.FROZEN, StudentStatus.LEFT, StudentStatus.WAITING, StudentStatus.TRIAL)),
        or_(*[and_(func.extract("month", Student.birth_date) == m, func.extract("day", Student.birth_date) == dd) for m, dd in days]))
        .order_by(Student.full_name)))
    by_branch: dict[int, list] = {}
    for st in rows:
        by_branch.setdefault(st.branch_id, []).append(st)
    marks = {StudentStatus.FROZEN: "заморозка", StudentStatus.LEFT: "ушёл"}
    sent = 0
    for bid, people in by_branch.items():
        names = []
        for st in people:
            age = d.year - st.birth_date.year
            names.append(f"{st.full_name} ({age}{', ' + marks[st.status] if st.status in marks else ''})")
        title = f"Сегодня день рождения: {len(people)}. Не забудьте поздравить"
        link = f"/students/{people[0].id}" if len(people) == 1 else "/students"
        for uid in await retention.branch_admins(db, bid):
            await crm.alert(db, uid, "birthday", title, body="; ".join(names)[:900], link=link)
            sent += 1
    return sent + await staff_birthdays(db, d, days)


async def staff_birthdays(db: AsyncSession, d, days) -> int:
    """Owner, 02.12.2026: the branch admin and the methodist are told every day which colleague has a birthday."""
    from app.models import Branch, User, UserBranch
    from app.models.identity import UserKind
    from app.services import crm, retention

    staff = list(await db.scalars(select(User).where(
        User.kind == UserKind.STAFF, User.archived_at.is_(None), User.is_active.is_(True), User.birth_date.is_not(None),
        or_(*[and_(func.extract("month", User.birth_date) == m, func.extract("day", User.birth_date) == dd) for m, dd in days]))
        .order_by(User.full_name)))
    if not staff:
        return 0
    branches = list(await db.scalars(select(Branch.id).where(Branch.archived_at.is_(None))))
    to: dict[int, dict[int, User]] = {}
    for u in staff:
        own = set(await db.scalars(select(UserBranch.branch_id).where(UserBranch.user_id == u.id)))
        for bid in branches:
            if own and bid not in own:  # no branch = works for the whole school
                continue
            who = set(await retention.methodists(db, bid)) if await retention.has_methodists(db) else set()
            for uid in who | set(await retention.branch_admins(db, bid)):
                to.setdefault(uid, {})[u.id] = u
    sent = 0
    for uid, people in sorted(to.items()):
        rows = sorted(people.values(), key=lambda x: x.full_name)
        title = f"Сегодня день рождения у коллег: {len(rows)}. Не забудьте поздравить"
        body = "; ".join(f"{u.full_name}{' (' + u.position + ')' if u.position else ''}" for u in rows)[:900]
        await crm.alert(db, uid, "birthday", title, body=body, link="/settings/staff")
        sent += 1
    return sent


async def binotel_sync(db: AsyncSession) -> dict:
    """Incoming calls of the Binotel telephony. A refusal of Binotel never stops the other jobs."""
    from app.services import binotel

    try:
        return await binotel.sync(db)
    except RuntimeError as e:
        await db.rollback()
        log.warning("binotel sync refused: %s", e)
        return {"ok": False, "reason": str(e)[:200]}


async def minutely(db: AsyncSession) -> dict:
    out = {"attendance": await attendance_reminders(db), "stale_leads": await stale_leads(db),
           "overdue_tasks": await overdue_tasks(db), "lead_control": await lead_control(db), "complaints": await complaint_deadlines(db),
           "birthdays": await birthdays(db)}
    await db.commit()
    if await once("test-sessions-expire", 600):  # a group test whose time is over closes by itself, even if nobody opens it
        from app.modules.assessment.sessions import expire_all
        try:
            out["tests_expired"] = await expire_all(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["tests_expired"] = {"error": type(e).__name__}
    if await once("staff-chat", 600):  # owner 15.12.2026: the common chat of all the staff
        from app.services.chats import sync_staff_chat
        out["staff_chat"] = await sync_staff_chat(db)
        await db.commit()
    from app.modules import methodist as _md
    out["teacher_reminders"] = await _md.teacher_reminders(db)
    if local(now()).hour >= 9 and await once(f"methodist-morning:{local(now()).date()}", 2 * DAY):
        out["methodist_morning"] = await _md.morning(db)
    from app.modules import branchdash as _bd
    if local(now()).hour >= 9 and await once(f"branch-morning:{local(now()).date()}", 2 * DAY):
        out["branch_morning"] = await _bd.notify(db, False)
    if local(now()).hour >= 18 and await once(f"branch-evening:{local(now()).date()}", 2 * DAY):
        out["branch_evening"] = await _bd.notify(db, True)
    if local(now()).hour >= 20 and await once(f"content-evening:{local(now()).date()}", 2 * DAY):
        from app.modules import content_plan as _cp  # ТЗ SMM v5 п. 9: 20:00 task for the SMM and the videographer
        out["content_evening"] = await _cp.evening_check(db)
    await db.commit()
    if await once("hiring", 300):  # «Найм» 24.12.2026: stuck cards, interview reminders, score sheets, internships
        from app.services import hiring as _hiring
        try:
            out["hiring"] = await _hiring.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001  never stop the other jobs of the minute
            await db.rollback()
            out["hiring_error"] = str(e)[:200]
    if await once("touches", 600):  # owner's ТЗ 26.12.2026: repeated touches as manager tasks
        from app.services import touches as _touches
        try:
            out["touches"] = await _touches.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["touches_error"] = str(e)[:200]
    if await once("ad_signals", 1800):  # owner's ТЗ креативов 26.12.2026: signals as targetologist tasks, once a day
        from app.services import creatives as _cr
        try:
            out["ad_signals"] = await _cr.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["ad_signals_error"] = str(e)[:200]
    if await once("closures", 120):  # owner's ТЗ 01.01.2027: messages about days off, the holiday question to the admins
        from app.services import closures as _cl
        try:
            out["closures"] = await _cl.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["closures_error"] = str(e)[:200]
    if await once("birthdays", 300):  # owner's ТЗ 26.12.2026: greetings in the chats, WhatsApp tasks for the office
        from app.services import birthdays as _bd
        try:
            out["birthdays"] = await _bd.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["birthdays_error"] = str(e)[:200]
    if await once("hh", 900):  # owner 27.12.2026: responses on hh.kz come into «Найм»
        from app.services import hh as _hh
        try:
            if (await _hh.state(db)).get("refresh"):
                out["hh"] = await _hh.poll(db)
                await db.commit()
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            out["hh_error"] = str(e)[:200]
    if await once("capi", 120):  # owner 24.12.2026: leads, trials and first payments go to Meta (Conversions API)
        from app.services import capi as _capi
        try:
            out["capi"] = await _capi.tick(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001  never stop the other jobs of the minute
            await db.rollback()
            out["capi"] = {"error": type(e).__name__}
    if await once("debt-control", 1800):  # twice an hour is enough
        from app.modules.work import debt
        out["debt"] = await debt.control(db)
        await db.commit()
    from app.services import meta as _meta
    if _meta.ads_ready() and await once("ads-hourly", 3600):  # owner 12.12: today's ads and the dollar rate during the day, not only at night
        out["ads"] = await ads_sync(db, 2)
        await db.commit()
        out["fx"] = await fx_sync(db, 3)
    if _meta.ig_token() and await once("ig-content-hourly", 3600):
        # owner 17.12.2026: the content plan marks «Вышло» by itself from Instagram
        from app.services import content_ig
        try:
            out["ig_content"] = await content_ig.sync(db)
        except Exception as e:  # never stop the other jobs of the minute
            await db.rollback()
            out["ig_content"] = {"error": type(e).__name__}
        from app.services import smm as _smm  # ТЗ SMM v5 п. 6.3: subscribers, likes and comments of the week
        try:
            out["smm_stats"] = await _smm.refresh(db)
        except Exception as e:
            await db.rollback()
            out["smm_stats"] = {"error": type(e).__name__}
    if await once("ig-live", 300):  # ТЗ п. 9: a stream of the plan, found live or missing 30 minutes after its time
        from app.models.plan import ContentPlanItem
        from app.services import smm as _smm
        if await db.scalar(select(ContentPlanItem.id).where(ContentPlanItem.day == today(), ContentPlanItem.status.in_(("planned", "ready")),
                                                            ContentPlanItem.format.ilike("%эфир%") | ContentPlanItem.format.ilike("%live%")).limit(1)):
            try:
                out["ig_live"] = await _smm.live_check(db, get_kv())
            except Exception as e:
                await db.rollback()
                out["ig_live"] = {"error": type(e).__name__}
    if await once("contracts-new", 600):  # owner 17.12.2026: every student who starts studying gets a contract number
        from app.models.contract import Contract as _C
        from app.services import contract as _ct
        for st in await db.scalars(select(Student).where(Student.archived_at.is_(None), Student.status.not_in(_ct.SKIP_STATUSES),
                                                         ~select(_C.id).where(_C.student_id == Student.id).exists()).limit(200)):
            await _ct.ensure(db, st)
        await db.commit()
    out["wa_retried"] = await retry_failed(db)
    await db.commit()
    out["calls"] = await binotel_sync(db)
    return out


# ---------- nightly ----------
async def mark_left(db: AsyncSession) -> int:
    """No group and no visit for N days → «Ушёл», and a card in the return funnel."""
    days = int(await setting(db, "left_after_days"))
    cutoff = now() - timedelta(days=days)
    in_group = exists().where(GroupMember.student_id == Student.id, GroupMember.left_on.is_(None))
    rows = await db.scalars(select(Student).where(
        Student.archived_at.is_(None), Student.status.in_((StudentStatus.ACTIVE, StudentStatus.FINISHED)), ~in_group,
        func.coalesce(Student.last_visit_at, Student.created_at) < cutoff).limit(500))
    n = 0
    for s in rows:
        s.status, s.left_at = StudentStatus.LEFT, now()
        lead = await retention.return_card(db, s, None, "left", f"Ушёл: нет занятий {days} дней")
        await write_audit(db, actor_id=None, action="student.left", entity="student", entity_id=s.id,
                          branch_id=s.branch_id, after={"return_lead_id": lead.id if lead else None}, note=f"Нет занятий {days} дней")
        n += 1
    return n


async def leave_followups(db: AsyncSession) -> int:
    """One-off, run by hand after the update that sends «ушёл» through the methodist: students whom staff already
    marked «ушёл» on the site without a reason get a task for the methodist. Safe to repeat."""
    from app.models import AuditLog, Role
    from app.models.identity import UserRole
    from app.services import retention

    owner = await db.scalar(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "owner").limit(1))
    manual = select(AuditLog.entity_id).where(AuditLog.entity == "student", AuditLog.action == "student.update",
                                              AuditLog.after["status"].astext == "left")
    n = 0
    for s in await db.scalars(select(Student).where(
            Student.archived_at.is_(None), Student.status == StudentStatus.LEFT, Student.leave_reason.is_(None),
            Student.id.in_(manual))):
        t = await retention.follow_up(
            db, s, "leave", f"Связаться с учеником: {s.full_name} отмечен как ушедший",
            "Ученику поставили статус «Ушёл» без причины. Свяжитесь с учеником или родителями и в карточке ученика "
            "нажмите «Решение»: ушёл (с причиной и когда может вернуться) или остаётся.", owner, hours=72)
        n += t is not None
    await db.commit()
    return n


async def close_left_members(db: AsyncSession) -> int:
    """One-off, run by hand after the update: students already «ушёл» who are still listed in a group leave it the
    day after they left, so they are no longer on the attendance list. Marked attendance is not touched. Safe to repeat."""
    from app.services import retention

    n = 0
    for s in await db.scalars(select(Student).where(
            Student.archived_at.is_(None), Student.status == StudentStatus.LEFT,
            exists().where(GroupMember.student_id == Student.id, GroupMember.left_on.is_(None)))):
        n += await retention.leave_groups(db, s, local(s.left_at).date() if s.left_at else today())
    await db.commit()
    return n


async def _dupes(db: AsyncSession, keep: str, commit: bool):
    """One-off, run by hand: a group's day with two lessons where one was created over a held one. `old` keeps the
    lesson that was there first, `new` the lesson of the schedule in force. Preview changes nothing."""
    import json
    from datetime import date

    from app.services import dupes

    since = date(2026, 11, 1)
    res = await dupes.fix(db, since, keep, None) if commit else {"items": await dupes.find(db, since, keep)}
    return json.dumps(res, ensure_ascii=False, indent=1)


async def close_finished_groups(db: AsyncSession, commit: bool) -> dict:
    """One-off, run by hand: groups finished before «Завершить» learned to stop the schedule. Their schedule ends,
    lessons that have not started are cancelled, members leave. Held and marked lessons are not touched. Safe to repeat."""
    from app.models import ScheduleRule

    out = {"commit": commit, "groups": [], "rules": 0, "lessons": 0, "members": 0}
    for g in await db.scalars(select(Group).where(Group.archived_at.is_not(None)).order_by(Group.id)):
        day = local(g.archived_at).date()
        rules = [r for r in await db.scalars(select(ScheduleRule).where(ScheduleRule.group_id == g.id, ScheduleRule.archived_at.is_(None)))
                 if r.valid_to is None or r.valid_to > day]
        lessons = list(await db.scalars(select(Lesson).where(
            Lesson.group_id == g.id, Lesson.status == LessonStatus.PLANNED, Lesson.attendance_marked_at.is_(None),
            Lesson.starts_at > g.archived_at)))
        members = list(await db.scalars(select(GroupMember).where(GroupMember.group_id == g.id, GroupMember.left_on.is_(None))))
        if not (rules or lessons or members):
            continue
        out["groups"].append(f"{g.id} {g.name}: расписаний {len(rules)}, уроков {len(lessons)}, учеников {len(members)}")
        out["rules"] += len(rules); out["lessons"] += len(lessons); out["members"] += len(members)
        if commit:
            for r in rules:
                r.valid_to = max(day, r.valid_from)
            for x in lessons:
                x.status, x.cancel_reason = LessonStatus.CANCELLED, "Группа закрыта"
            for m in members:
                m.left_on = max(day, m.joined_on)
    if commit:
        await db.commit()
    return out


async def ig_check(db: AsyncSession) -> int:
    """What the school's Instagram key can read (posts, stories, statistics, other accounts of the content plan).
    Prints statuses and counts only, never the key."""
    from app.models.plan import ContentPlanItem
    from app.services import meta

    accounts = sorted({a for a in await db.scalars(select(ContentPlanItem.account).distinct()) if a})
    import re
    names = sorted({w.lstrip("@").lower() for a in accounts for w in re.split(r"[\s,;/]+", a)
                    if re.fullmatch(r"@?[A-Za-z0-9._]{3,30}", w) and ("@" in w or "." in w)})
    for line in await meta.ig_check(names):
        print(line)
    return 0


async def instagram_names(db: AsyncSession) -> int:
    """Instagram contacts saved without a name get the name and @username from their profile. Safe to repeat."""
    from app.models import ExternalContact, Lead
    from app.modules.inbox.service import NO_NAME
    from app.services import meta

    n = 0
    for c in await db.scalars(select(ExternalContact).where(
            ExternalContact.channel == "instagram", or_(ExternalContact.display_name.is_(None), ExternalContact.username.is_(None)))
            .order_by(ExternalContact.id.desc()).limit(200)):
        name, username = await meta.ig_profile(c.external_id)
        if not (name or username):
            continue
        c.username = c.username or username
        c.display_name = c.display_name or name or f"@{username}"
        lead = await db.get(Lead, c.lead_id) if c.lead_id else None
        if lead and lead.full_name == NO_NAME:
            lead.full_name = c.display_name
        n += 1
    await db.commit()
    return n


async def block_nonpayers(db: AsyncSession) -> int:
    """Rules: no payment within N days after lessons ran out → portal access is blocked until payment."""
    days = int(await setting(db, "nonpayment_block_days"))
    cutoff = now() - timedelta(days=days)
    rows = await db.scalars(select(Student).where(
        Student.archived_at.is_(None), Student.access_blocked_at.is_(None), Student.lessons_left <= 0,
        Student.status == StudentStatus.ACTIVE))
    n = 0
    for s in rows:
        last_positive = await db.scalar(select(func.max(BalanceEntry.id)).where(
            BalanceEntry.student_id == s.id, BalanceEntry.lessons_after > 0))
        ran_out = await db.scalar(select(func.min(BalanceEntry.at)).where(
            BalanceEntry.student_id == s.id, BalanceEntry.id > (last_positive or 0)))
        if ran_out is None or ran_out > cutoff or (s.last_payment_at and s.last_payment_at > ran_out):
            continue
        s.access_blocked_at = now()
        await write_audit(db, actor_id=None, action="student.blocked", entity="student", entity_id=s.id,
                          branch_id=s.branch_id, note=f"Нет оплаты {days} дней после окончания уроков")
        n += 1
    return n


async def sync_freezes(db: AsyncSession) -> dict:
    """Status follows the freeze dates (QA B-5): a freeze that has started → «заморожен»; one that has ended or was
    cancelled → back to «учится». ends_on is the first day back."""
    d = today()
    running = and_(Freeze.student_id == Student.id, Freeze.starts_on <= d,
                   func.coalesce(Freeze.ended_early_on, Freeze.ends_on) > d)
    out = {"frozen": 0, "unfrozen": 0}
    for s in await db.scalars(select(Student).where(Student.archived_at.is_(None), Student.status.in_(StudentStatus.FREEZABLE),
                                                    exists().where(running)).with_for_update(skip_locked=True)):
        s.status = StudentStatus.FROZEN
        await write_audit(db, actor_id=None, action="student.freeze_started", entity="student", entity_id=s.id,
                          branch_id=s.branch_id)
        out["frozen"] += 1
    for s in await db.scalars(select(Student).where(Student.status == StudentStatus.FROZEN, ~exists().where(running))
                              .with_for_update(skip_locked=True)):
        in_group = await db.scalar(select(GroupMember.id).where(GroupMember.student_id == s.id, GroupMember.left_on.is_(None)).limit(1))
        s.status = StudentStatus.ACTIVE if in_group else StudentStatus.WAITING
        await write_audit(db, actor_id=None, action="student.freeze_ended", entity="student", entity_id=s.id,
                          branch_id=s.branch_id, note="Заморозка закончилась")
        out["unfrozen"] += 1
    return out


async def spawn_recurring_tasks(db: AsyncSession) -> int:
    """A recurring task is a template: each day (or its weekday) a fresh copy goes to the same people."""
    d = today()
    start = at_local(d, datetime.min.time())
    n = 0
    for tpl in await db.scalars(select(Task).where(Task.archived_at.is_(None), Task.recurrence.is_not(None),
                                                   Task.parent_task_id.is_(None), Task.link_type.is_distinct_from("lead"))):
        if tpl.recurrence == "weekly" and local(tpl.created_at).weekday() != d.weekday():
            continue
        if await db.scalar(select(Task.id).where(Task.parent_task_id == tpl.id, Task.created_at >= start)):
            continue
        due = (at_local(d, local(tpl.due_at).time()) if tpl.due_at else end_of_local_day(now()))
        copy = Task(title=tpl.title, description=tpl.description, creator_id=tpl.creator_id, branch_id=tpl.branch_id,
                    priority=tpl.priority, due_at=due, status=TaskStatus.NEW, link_type=tpl.link_type, link_id=tpl.link_id,
                    parent_task_id=tpl.id)
        db.add(copy)
        await db.flush()
        for uid in await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == tpl.id)):
            db.add(TaskAssignee(task_id=copy.id, user_id=uid))
            await notify_user(db, uid, "task", f"Задача на сегодня: {copy.title}", link=f"/tasks/{copy.id}")
        n += 1
    return n


async def recurring_expenses(db: AsyncSession) -> int:
    """Regular expenses (rent, internet…) are booked automatically on their day of the month."""
    d = today()
    period = period_of(d)
    n = 0
    for tpl in await db.scalars(select(Expense).where(Expense.archived_at.is_(None), Expense.recurring.is_(True),
                                                      Expense.source_ref.is_(None))):
        if (tpl.recurring_day or tpl.spent_on.day) > d.day or period_of(tpl.spent_on) == period:
            continue
        ref = f"recurring:{tpl.id}:{period}"
        if await db.scalar(select(Expense.id).where(Expense.source_ref == ref)):
            continue
        db.add(Expense(branch_id=tpl.branch_id, category_id=tpl.category_id, amount=tpl.amount, spent_on=d, note=tpl.note,
                       source_ref=ref, created_by=tpl.created_by))
        n += 1
    return n


async def auto_coins(db: AsyncSession) -> int:
    """Birthday coins, and on the 1st — «месяц без пропусков» for the month that just ended."""
    d = today()
    n = 0
    for s in await db.scalars(select(Student).where(
            Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE,
            func.extract("month", Student.birth_date) == d.month, func.extract("day", Student.birth_date) == d.day)):
        n += await award_auto(db, s.id, "birthday", ("birthday", d.year), "С днём рождения!")
    if d.day == 1:
        prev_end = at_local(d, datetime.min.time())
        first = (d - timedelta(days=1)).replace(day=1)
        prev_start = at_local(first, datetime.min.time())
        rows = (await db.execute(
            select(Attendance.student_id, func.count(),
                   func.count().filter(Attendance.status.in_((AttendanceStatus.PRESENT, AttendanceStatus.LATE))))
            .join(Lesson, Lesson.id == Attendance.lesson_id)
            .where(Lesson.starts_at >= prev_start, Lesson.starts_at < prev_end, Attendance.student_id.is_not(None))
            .group_by(Attendance.student_id))).all()
        tag = first.year * 100 + first.month
        for sid, total, present in rows:
            if total >= 4 and total == present:
                n += await award_auto(db, sid, "perfect_month", ("month", tag), "Месяц без пропусков")
    return n


async def ads_sync(db: AsyncSession, days: int = 7) -> dict:
    """Facebook / Instagram ads statistics of the last week. A refusal of Meta never stops the other night jobs."""
    from app.services import ads

    try:
        return await ads.sync(db, days=min(max(days, 1), 90))
    except RuntimeError as e:
        log.warning("ads sync refused: %s", e)
        return {"ok": False, "reason": str(e)[:200]}


async def fx_sync(db: AsyncSession, days: int = 1) -> dict:
    """The National Bank's dollar rate of the last days; a failed request never stops the other jobs."""
    from app.services import fx

    try:
        out = await fx.sync(db, days)
        await db.commit()
        return out
    except Exception as e:  # noqa: BLE001 — a rate is a nicety, never a reason to stop the night
        await db.rollback()
        log.warning("fx sync failed: %s", e)
        return {"ok": False}


async def ads_sync_cli(db: AsyncSession, days: int = 7) -> dict:
    """`python -m app.jobs ads-sync [days]`: the same reading, saved at once (up to 90 days back)."""
    out = await ads_sync(db, days)
    await db.commit()
    return out


async def staff_chat(db: AsyncSession) -> dict:
    """`python -m app.jobs staff-chat`: make or refresh the common chat of the staff now (minutely does it every 10 min)."""
    from app.services.chats import sync_staff_chat

    out = await sync_staff_chat(db)
    await db.commit()
    return out


async def nightly(db: AsyncSession) -> dict:
    out = {"lessons": await extend_all(db), "tasks": await spawn_recurring_tasks(db)}
    await db.commit()
    out["freezes"] = await sync_freezes(db)
    out["left"] = await mark_left(db)
    out["blocked"] = await block_nonpayers(db)
    out["expenses"] = await recurring_expenses(db)
    out["coins"] = await auto_coins(db)
    from app.services.payroll import accrue_salaries
    out["salaries"] = await accrue_salaries(db)
    from app.modules import plan
    out["plan_students"] = await plan.snapshot_students(db)
    from app.modules import library
    out["library"] = await library.sweep(db)
    from app.services import group_bonus
    out["group_bonus"] = await group_bonus.monthly(db)  # accruals are made once per group and month, a second run adds nothing
    from app.services import meta
    out["instagram_token"] = await meta.ig_refresh()
    out["instagram_names"] = await instagram_names(db)
    await db.commit()
    out["ads"] = await ads_sync(db)
    await db.commit()
    if meta.ads_ready():
        out["fx"] = await fx_sync(db, 40)  # the first night fills the last weeks, later nights read only what is missing
    return out


async def _run(job) -> dict:
    async with SessionLocal() as db:
        return await job(db)


async def review_account(db: AsyncSession) -> dict:
    """The test student the app stores' reviewer signs in as (phone from OE_REVIEW_PHONE): no group, no money, no real data."""
    from app.core.config import get_settings
    from app.core.security import normalize_phone
    from app.models import Branch, Student, User
    from app.models.identity import UserKind
    from app.modules.students.router import upsert_portal_user

    s = get_settings()
    if not s.review_phone or not s.review_code:
        return {"error": "OE_REVIEW_PHONE and OE_REVIEW_CODE are not set"}
    phone = normalize_phone(s.review_phone)
    if len(phone) != 12:
        return {"error": "OE_REVIEW_PHONE is not a phone number"}
    name = "App Review (тестовый вход)"
    st = await db.scalar(select(Student).where(Student.phone == phone, Student.archived_at.is_(None)))
    if st is not None and st.full_name != name:
        return {"error": "this phone belongs to a real student, choose another one"}
    u = await db.scalar(select(User).where(User.phone == phone))
    if u is not None and (u.kind != UserKind.STUDENT or (st is None and u.full_name != name)):
        return {"error": "this phone is already used by another account, choose another one"}
    made = st is None
    if made:
        branch = await db.scalar(select(Branch).order_by(Branch.id).limit(1))
        st = Student(full_name=name, phone=phone, branch_id=branch.id, status=StudentStatus.WAITING,
                     notes="Тестовый вход для проверки приложения в Google Play и App Store. Не удалять.")
        db.add(st)
        await db.flush()
    u = await upsert_portal_user(db, phone, name, UserKind.STUDENT)
    st.user_id = u.id
    await write_audit(db, actor_id=None, action="student.review_account", entity="student", entity_id=st.id, branch_id=st.branch_id)
    await db.commit()
    return {"student_id": st.id, "created": made, "branch_id": st.branch_id}


async def about_add(db: AsyncSession, path: str) -> dict:
    """«О нас»: put a Word file on the page from the server's disk (python -m app.jobs about-add /path/file.docx).
    A file with the same name already on the page is replaced, not added twice."""
    import os

    from app.models import AboutDoc
    from app.services import docx_blocks

    name = os.path.basename(path)[-200:]
    with open(path, "rb") as f:
        blocks = docx_blocks.parse(f.read())
    d = await db.scalar(select(AboutDoc).where(AboutDoc.file_name == name, AboutDoc.archived_at.is_(None)))
    if d is None:
        last = await db.scalar(select(func.max(AboutDoc.position)).where(AboutDoc.archived_at.is_(None)))
        title = next((b["text"] for b in blocks if b["t"] == "h"), name.rsplit(".", 1)[0])[:200]
        d = AboutDoc(title=title, file_name=name, position=(last or 0) + 1, blocks=blocks)
        db.add(d)
        what = "added"
    else:
        d.blocks, what = blocks, "replaced"
    await db.commit()
    return {"about": what, "id": d.id, "title": d.title, "blocks": len(blocks)}


async def _bot_loop() -> None:
    """Owner 23.12.2026: the bot answers at once, so it runs on its own and never waits for a slow minutely job."""
    from app.services import bot as _bot

    while True:
        try:
            r = await _run(_bot.tick)
            if r:
                log.info("bot %s", r)
        except Exception:
            log.exception("bot tick failed")
        await asyncio.sleep(10)


async def loop() -> None:
    """Pushes every 5 s (ТЗ: push ≤ 1 min), minutely jobs every 60 s, nightly at 03:00 school time; the bot apart."""
    from app.services.push import push_pending

    bot_task = asyncio.create_task(_bot_loop())  # noqa: F841  (kept alive by the reference)
    last_night, last_minute = None, 0.0
    while True:
        try:
            await _run(push_pending)
            if time.monotonic() - last_minute >= 60:
                last_minute = time.monotonic()
                log.info("minutely %s", await _run(minutely))
            t = local(now())
            if t.hour == 3 and last_night != t.date():
                log.info("nightly %s", await _run(nightly))
                last_night = t.date()
        except Exception:
            log.exception("job failed")
        await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "loop"
    if cmd == "loop":
        asyncio.run(loop())
    else:
        print(asyncio.run(_run({"minutely": minutely, "nightly": nightly, "leave-followups": leave_followups,
                                 "close-left-members": close_left_members, "staff-chat": staff_chat, "review-account": review_account,
                                 "instagram-names": instagram_names, "ig-check": ig_check, "test-words-preview": lambda db: __import__("app.services.test_words", fromlist=["x"]).run(db, False), "test-words-fix": lambda db: __import__("app.services.test_words", fromlist=["x"]).run(db, True), "lead-chat-preview": lambda db: __import__("app.services.lead_chat", fromlist=["x"]).backfill(db, False), "lead-chat-fix": lambda db: __import__("app.services.lead_chat", fromlist=["x"]).backfill(db, True), "contracts-preview": lambda db: __import__("app.services.contract", fromlist=["x"]).backfill(db, False), "contracts-fix": lambda db: __import__("app.services.contract", fromlist=["x"]).backfill(db, True), "ig-content-preview": lambda db: __import__("app.services.content_ig", fromlist=["x"]).sync(db, None, commit=False), "ig-content-fix": lambda db: __import__("app.services.content_ig", fromlist=["x"]).sync(db, None), "ads-sync": lambda db: ads_sync_cli(db, int(sys.argv[2]) if len(sys.argv) > 2 else 7), "fx-sync": lambda db: fx_sync(db, int(sys.argv[2]) if len(sys.argv) > 2 else 40), "binotel-sync": binotel_sync, "smm-import-preview": lambda db: __import__("app.services.smm", fromlist=["x"]).import_file(db, sys.argv[2], False), "smm-import-fix": lambda db: __import__("app.services.smm", fromlist=["x"]).import_file(db, sys.argv[2], True), "tests-rename-preview": lambda db: __import__("app.services.test_names", fromlist=["x"]).rename(db, False), "tests-rename-fix": lambda db: __import__("app.services.test_names", fromlist=["x"]).rename(db, True), "parent-phones-preview": lambda db: __import__("app.services.portal_accounts", fromlist=["x"]).parent_phones(db, False), "parent-phones-fix": lambda db: __import__("app.services.portal_accounts", fromlist=["x"]).parent_phones(db, True), "target-source-preview": lambda db: __import__("app.services.target", fromlist=["x"]).backfill(db, False), "target-source-fix": lambda db: __import__("app.services.target", fromlist=["x"]).backfill(db, True), "target-gap": lambda db: __import__("app.services.ad_gap", fromlist=["x"]).run(db, *[__import__("datetime").date.fromisoformat(x) for x in sys.argv[2:4]]), "smm-refresh": lambda db: __import__("app.services.smm", fromlist=["x"]).refresh(db), "bot-check": lambda db: __import__("app.services.bot", fromlist=["x"]).check(db), "birthdays": birthdays,
                                 "test-bpt2": lambda db: __import__("app.services.test_data", fromlist=["seed_bpt2"]).seed_bpt2(db),
                                 "about-add": lambda db: about_add(db, sys.argv[2]),
                                 "final-bonus-preview": lambda db: __import__("app.modules.assessment.router", fromlist=["x"]).final_bonus_backfill(db, False, *[__import__("datetime").date.fromisoformat(x) for x in sys.argv[2:4]]),
                                 "final-bonus-fix": lambda db: __import__("app.modules.assessment.router", fromlist=["x"]).final_bonus_backfill(db, True, *[__import__("datetime").date.fromisoformat(x) for x in sys.argv[2:4]]),
                                 "late-sale-bonus-preview": lambda db: __import__("app.modules.finance.payments", fromlist=["x"]).late_entry_backfill(db, False, __import__("datetime").date.fromisoformat(sys.argv[2] if len(sys.argv) > 2 else "2026-12-01")),
                                 "late-sale-bonus-fix": lambda db: __import__("app.modules.finance.payments", fromlist=["x"]).late_entry_backfill(db, True, __import__("datetime").date.fromisoformat(sys.argv[2] if len(sys.argv) > 2 else "2026-12-01")),
                                 "group-levels-preview": lambda db: __import__("app.services.group_levels", fromlist=["x"]).backfill(db, sys.argv[2], False),
                                 "group-levels-fix": lambda db: __import__("app.services.group_levels", fromlist=["x"]).backfill(db, sys.argv[2], True),
                                 "certificates-preview": lambda db: __import__("app.services.certificates", fromlist=["x"]).backfill(db, False),
                                 "certificates-fix": lambda db: __import__("app.services.certificates", fromlist=["x"]).backfill(db, True),
                                 "tests-import-preview": lambda db: __import__("app.services.test_import", fromlist=["run"]).run(db, sys.argv[2], False),
                                 "tests-import-fix": lambda db: __import__("app.services.test_import", fromlist=["run"]).run(db, sys.argv[2], True),
                                 "vocab-import-preview": lambda db: __import__("app.services.vocab_import", fromlist=["run"]).run(db, sys.argv[2], False),
                                 "vocab-import-fix": lambda db: __import__("app.services.vocab_import", fromlist=["run"]).run(db, sys.argv[2], True),
                                 "training-tests-import-preview": lambda db: __import__("app.services.staff_test_import", fromlist=["run"]).run(db, sys.argv[2], False),
                                 "training-tests-import-fix": lambda db: __import__("app.services.staff_test_import", fromlist=["run"]).run(db, sys.argv[2], True),
                                 "plan-seed": lambda db: __import__("app.services.plan", fromlist=["seed"]).seed(db),
                                 "lesson-duplicates-preview-old": lambda db: _dupes(db, "old", False),
                                 "lesson-duplicates-preview-new": lambda db: _dupes(db, "new", False),
                                 "lesson-duplicates-fix-old": lambda db: _dupes(db, "old", True),
                                 "lesson-duplicates-fix-new": lambda db: _dupes(db, "new", True),
                                 "finished-groups-preview": lambda db: close_finished_groups(db, commit=False),
                                 "finished-groups-fix": lambda db: close_finished_groups(db, commit=True),
                                 "left-to-funnel-preview": lambda db: retention.left_to_funnel(db, False),
                                 "left-to-funnel-fix": lambda db: retention.left_to_funnel(db, True),
                                 "noshow-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_noshow"]).recalc_noshow(db, False),
                                 "noshow-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_noshow"]).recalc_noshow(db, True),
                                 "trial-duo-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_trial_duo"]).recalc_trial_duo(db, False),
                                 "trial-duo-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_trial_duo"]).recalc_trial_duo(db, True),
                                 "lesson-levels-preview": lambda db: __import__("app.services.lesson_levels", fromlist=["run"]).run(db, False),
                                 "lesson-levels-fix": lambda db: __import__("app.services.lesson_levels", fromlist=["run"]).run(db, True),
                                 "level-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_level"]).recalc_level(db, False),
                                 "level-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_level"]).recalc_level(db, True),
                                 "left-fine-preview": lambda db: retention.left_fines(db, sys.argv[2], False),
                                 "left-fine-fix": lambda db: retention.left_fines(db, sys.argv[2], True),
                                 "at-once-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_at_once"]).recalc_at_once(db, False),
                                 "at-once-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_at_once"]).recalc_at_once(db, True),
                                 "group-bonus-preview": lambda db: (lambda gb: gb.run(db, gb.prev_period(), False))(__import__("app.services.group_bonus", fromlist=["run"])),
                                 "group-bonus-fix": lambda db: (lambda gb: gb.run(db, gb.prev_period(), True))(__import__("app.services.group_bonus", fromlist=["run"])),
                                 "group-restore-preview": lambda db: __import__("app.services.group_restore", fromlist=["by_name"]).by_name(db, sys.argv[2], False),
                                 "group-restore-fix": lambda db: __import__("app.services.group_restore", fromlist=["by_name"]).by_name(db, sys.argv[2], True),
                                 "leads-assign-preview": lambda db: assign_leads(db, False),
                                 "leads-assign-fix": lambda db: assign_leads(db, True),
                                 "student-accounts-preview": lambda db: __import__("app.services.portal_accounts", fromlist=["grant"]).grant(db, False),
                                 "student-accounts-fix": lambda db: __import__("app.services.portal_accounts", fromlist=["grant"]).grant(db, True),
                                 "norm-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_norm"]).recalc_norm(db, False),
                                 "norm-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_norm"]).recalc_norm(db, True),
                                 "absent-pay-preview": lambda db: __import__("app.services.payroll", fromlist=["recalc_absent"]).recalc_absent(db, False),
                                 "absent-pay-fix": lambda db: __import__("app.services.payroll", fromlist=["recalc_absent"]).recalc_absent(db, True),
                                 "hr-templates-preview": lambda db: __import__("app.services.hiring", fromlist=["x"]).load_templates(db, sys.argv[2], False),
                                 "hr-templates-fix": lambda db: __import__("app.services.hiring", fromlist=["x"]).load_templates(db, sys.argv[2], True),
                                 "book-lessons-preview": lambda db: bookpay.restore_lessons(db, commit=False),
                                 "book-lessons-fix": lambda db: bookpay.restore_lessons(db, commit=True)}[cmd])))
