"""«Обратная связь родителю» as a task (owner, 21.12.2026).

On the 20th of each month every teacher gets a task for each active student of his groups who has no parent feedback
this month yet. The teacher closes it with the text of the feedback: it is saved as the student's parent feedback, sent
to the parent's chat (the student's own when the card has no parent) and shown in the cabinet under «Обратная связь».
Feedback written from the student's card closes the month's task as well."""
from datetime import date, time, timedelta

from sqlalchemy import select

from app.models import (Chat, ChatMember, ChatMessage, Group, GroupMember, ParentFeedback, Student, StudentGuardian, Task,
                        TaskAssignee, User)
from app.models.learning import StudentStatus
from app.models.work import TaskStatus
from app.services.clock import at_local, now, today

KIND = "parent_feedback"
TEACHING = ("group", "duo", "individual")
OPEN = (TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW)


def _month(d: date) -> tuple[date, date]:
    first = d.replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


async def make(db, d: date | None = None) -> int:
    """The tasks of the month (idempotent: one task per teacher, student and month)."""
    from app.services.messaging import notify_user

    d = d or today()
    first, last = _month(d)
    month = f"{d:%Y-%m}"
    given = set((await db.execute(select(ParentFeedback.teacher_id, ParentFeedback.student_id).where(
        ParentFeedback.given_on >= first, ParentFeedback.given_on <= last))).all())
    have = set((await db.execute(select(Task.creator_id, Task.link_id).where(
        Task.auto_kind == KIND, Task.extra["month"].astext == month))).all())
    pairs: dict[tuple[int, int], Student] = {}
    for tid, s in (await db.execute(select(Group.teacher_id, Student).join(GroupMember, GroupMember.group_id == Group.id)
                                    .join(Student, Student.id == GroupMember.student_id).where(
            Group.archived_at.is_(None), Group.status != "finished", Group.kind.in_(TEACHING), Group.teacher_id.is_not(None),
            GroupMember.left_on.is_(None), Student.archived_at.is_(None), Student.status == StudentStatus.ACTIVE))).all():
        pairs.setdefault((tid, s.id), s)
    due = at_local(last, time(20, 0))
    per: dict[int, int] = {}
    for (tid, sid), s in sorted(pairs.items(), key=lambda x: (x[0][0], x[1].full_name)):
        if (tid, sid) in given or (tid, sid) in have:
            continue
        t = Task(title=f"Обратная связь родителю: {s.full_name}"[:255], creator_id=tid, branch_id=s.branch_id, priority="normal",
                 status=TaskStatus.NEW, due_at=due, link_type="student", link_id=s.id, auto_kind=KIND,
                 extra={"month": month, "student_id": s.id},
                 description=f"Свяжитесь с родителем и закройте задачу текстом обратной связи за {d:%m.%Y}: "
                             "он уйдёт родителю в чат и появится в кабинете ученика.")
        db.add(t)
        await db.flush()
        db.add(TaskAssignee(task_id=t.id, user_id=tid))
        per[tid] = per.get(tid, 0) + 1
    for tid, n in per.items():
        await notify_user(db, tid, "task", f"Обратная связь родителям: {n} задач", link="/tasks")
    await db.commit()
    return sum(per.values())


async def _send(db, teacher: User, to: User, text: str) -> None:
    """A message from the teacher in his direct chat with the parent (made when there is none)."""
    from app.services.chats import add_member, direct_key
    from app.services.realtime import publish

    key = direct_key(teacher.id, to.id)
    chat = await db.scalar(select(Chat).where(Chat.direct_key == key))
    if chat is None:
        from app.models import UserBranch

        branch = await db.scalar(select(UserBranch.branch_id).where(UserBranch.user_id == teacher.id).limit(1))
        chat = Chat(kind="direct", direct_key=key, branch_id=branch, last_message_at=now())
        db.add(chat)
        await db.flush()
        await add_member(db, chat.id, teacher.id)
        await add_member(db, chat.id, to.id)
    msg = ChatMessage(chat_id=chat.id, sender_id=teacher.id, at=now(), kind="text", text=text[:4000])
    db.add(msg)
    chat.last_message_at = msg.at
    await db.flush()
    m = await db.scalar(select(ChatMember).where(ChatMember.chat_id == chat.id, ChatMember.user_id == teacher.id))
    if m is not None:
        m.last_read_id = msg.id
    event = {"type": "chat.message", "chat_id": chat.id, "message": {
        "id": msg.id, "chat_id": chat.id, "sender_id": teacher.id, "sender_name": teacher.full_name, "sender_kind": teacher.kind,
        "sender_position": None, "at": msg.at.isoformat(), "kind": "text", "text": msg.text, "file_url": None, "file_name": None,
        "pinned": False, "edited": False, "hidden": False}}
    for uid in (teacher.id, to.id):
        await publish(f"user:{uid}", event)


async def deliver(db, teacher_id: int, s: Student, text: str) -> int:
    """To every parent of the card who has a cabinet; without parents, to the student himself."""
    from app.services.messaging import notify_user

    teacher = await db.get(User, teacher_id)
    if teacher is None:
        return 0
    to = list(await db.scalars(select(User).join(StudentGuardian, StudentGuardian.user_id == User.id).where(
        StudentGuardian.student_id == s.id, User.is_active.is_(True), User.archived_at.is_(None))))
    if not to and s.user_id and (u := await db.get(User, s.user_id)) is not None and u.is_active:
        to = [u]
    body = f"Обратная связь по ученику {s.full_name}:\n{text}"
    for u in to:
        await _send(db, teacher, u, body)
        await notify_user(db, u.id, "feedback", f"Обратная связь от учителя: {s.full_name}", body=text[:300],
                          link="/portal/feedback-teacher")
    return len(to)


async def closed(db, t: Task, actor_id: int, text: str) -> None:
    """The task is done with its text: the feedback is saved and delivered."""
    s = await db.get(Student, t.link_id)
    if s is None:
        return
    teacher = t.creator_id
    f = ParentFeedback(student_id=s.id, teacher_id=teacher, given_on=today(), method="chat", text=text.strip()[:2000])
    db.add(f)
    await db.flush()
    sent = await deliver(db, teacher, s, f.text)
    t.extra = {**(t.extra or {}), "feedback_id": f.id, "sent_to": sent}


async def close_from_card(db, teacher_id: int, student_id: int, on: date, actor_id: int) -> None:
    """Feedback written from the student's card: the month's open task of that teacher is done too."""
    from app.models import TaskComment

    month = f"{on:%Y-%m}"
    for t in await db.scalars(select(Task).where(Task.auto_kind == KIND, Task.link_id == student_id, Task.creator_id == teacher_id,
                                                 Task.status.in_(OPEN), Task.extra["month"].astext == month)):
        t.status, t.done_at = TaskStatus.DONE, now()
        db.add(TaskComment(task_id=t.id, author_id=actor_id, at=now(), text="Обратная связь записана в карточке ученика"))
