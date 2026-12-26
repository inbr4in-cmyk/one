"""Internal chats: group chats follow group membership; direct chats follow the who-may-message-whom rules.

Hard rules (DECISIONS.md №3) that no role setting can lift:
  * student ↔ student — never (only the shared group chat);
  * parent ↔ parent — never;
  * parent ↔ student — only the parent's own child.
Everything else is decided by the staff member's chats.* permissions and their data scope, symmetrically:
a student or parent may write to a staff member exactly when that staff member may write to them.
"""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import NETWORK, OWN, Grants
from app.models import Chat, ChatMember, Group, GroupMember, Student, StudentGuardian, User
from app.models.identity import UserKind
from app.services.clock import now, today


async def grants_of(user: User) -> tuple[Grants, set[int]]:
    g = Grants()
    for ur in user.roles:
        if ur.role.archived_at is None:
            for p in ur.role.permissions:
                g.add(p.module, p.action, p.scope)
    return g, {b.branch_id for b in user.branches}


async def _students_of_user(db: AsyncSession, user: User) -> list[Student]:
    if user.kind == UserKind.STUDENT:
        return list(await db.scalars(select(Student).where(Student.user_id == user.id, Student.archived_at.is_(None))))
    if user.kind == UserKind.PARENT:
        return list(await db.scalars(
            select(Student).join(StudentGuardian, StudentGuardian.student_id == Student.id)
            .where(StudentGuardian.user_id == user.id, Student.archived_at.is_(None))
        ))
    return []


async def teaches(db: AsyncSession, teacher_id: int, student_ids: list[int]) -> bool:
    if not student_ids:
        return False
    row = await db.scalar(
        select(GroupMember.id).join(Group, Group.id == GroupMember.group_id)
        .where(Group.teacher_id == teacher_id, GroupMember.student_id.in_(student_ids), GroupMember.left_on.is_(None),
               Group.archived_at.is_(None)).limit(1)
    )
    return row is not None


async def staff_may_message(db: AsyncSession, staff: User, other: User) -> bool:
    grants, branches = await grants_of(staff)
    if other.kind == UserKind.STAFF:
        return grants.scope("chats", "message_staff") is not None
    action = "message_students" if other.kind == UserKind.STUDENT else "message_parents"
    scope = grants.scope("chats", action)
    if scope is None:
        return False
    if scope == NETWORK:
        return True
    students = await _students_of_user(db, other)
    if scope == OWN:
        return await teaches(db, staff.id, [s.id for s in students])
    return any(s.branch_id in branches for s in students)


async def direct_allowed(db: AsyncSession, a: User, b: User) -> tuple[bool, str]:
    if a.id == b.id:
        return False, "Нельзя написать самому себе"
    kinds = {a.kind, b.kind}
    if a.kind == b.kind == UserKind.STUDENT:
        return False, "Ученики не переписываются друг с другом лично — есть общий чат группы"
    if a.kind == b.kind == UserKind.PARENT:
        return False, "Родители не могут переписываться между собой"
    if kinds == {UserKind.STUDENT, UserKind.PARENT}:
        parent, student = (a, b) if a.kind == UserKind.PARENT else (b, a)
        own = await db.scalar(
            select(StudentGuardian.id).join(Student, Student.id == StudentGuardian.student_id)
            .where(StudentGuardian.user_id == parent.id, Student.user_id == student.id)
        )
        return (own is not None), ("" if own else "Родитель может писать только своему ребёнку")
    if a.kind == UserKind.STAFF and b.kind == UserKind.STAFF:
        ok = await staff_may_message(db, a, b)
        return ok, "" if ok else "Нет права писать сотрудникам"
    staff, other = (a, b) if a.kind == UserKind.STAFF else (b, a)
    if other is a:  # a student/parent starting the chat needs chats.message_staff too
        g, _ = await grants_of(a)
        if g.scope("chats", "message_staff") is None:
            return False, "Нет права писать сотрудникам"
    ok = await staff_may_message(db, staff, other)
    return ok, "" if ok else "Переписка с этим пользователем не разрешена"


def direct_key(a: int, b: int) -> str:
    x, y = sorted((a, b))
    return f"{x}:{y}"


async def add_member(db: AsyncSession, chat_id: int, user_id: int) -> None:
    m = await db.scalar(select(ChatMember).where(ChatMember.chat_id == chat_id, ChatMember.user_id == user_id))
    if m is None:
        db.add(ChatMember(chat_id=chat_id, user_id=user_id, joined_on=today()))
    elif m.left_on is not None:
        m.left_on = None
        m.joined_on = today()



_LOOKALIKE = set("OoОоDДдlIі|ЗзбБ")
_LOOKALIKE_DIGIT = {"o": "0", "о": "0", "d": "0", "д": "0", "l": "1", "i": "1", "і": "1", "|": "1", "з": "3", "б": "6"}
# Digits spelled out in Russian, Kazakh and English (QA C-10).
_WORD_DIGITS = {
    "ноль": "0", "нуль": "0", "один": "1", "одна": "1", "два": "2", "две": "2", "три": "3", "четыре": "4", "пять": "5",
    "шесть": "6", "семь": "7", "восемь": "8", "девять": "9",
    "нөл": "0", "бір": "1", "екі": "2", "үш": "3", "төрт": "4", "бес": "5", "алты": "6", "жеті": "7", "сегіз": "8", "тоғыз": "9",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9",
}
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
# Between digits of one number people put spaces, dots, dashes, brackets, slashes, commas, plus signs, underscores.
_SEPARATORS = re.compile(r"(?<=\d)[\s.\-()/\\,+_*~·•]+(?=\d)")
# Kazakhstan mobile: (+7 | 8)? 7XX XXX XX XX.
_KZ_MOBILE = re.compile(r"(?:[78]?7\d{9})")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)


def normalize_for_phone_check(text: str) -> str:
    """Brings the ways people hide a number to plain digits: other digit scripts, spelled-out digits,
    look-alike letters next to digits, invisible characters and separators inside the number."""
    t = unicodedata.normalize("NFKC", text).translate(_INVISIBLE).lower()
    t = "".join(str(unicodedata.digit(ch)) if ch.isdigit() else ch for ch in t)
    t = _WORD_RE.sub(lambda m: _WORD_DIGITS.get(m.group(0), m.group(0)), t)
    chars = list(t)
    for i, ch in enumerate(chars):
        if ch in _LOOKALIKE_DIGIT and any(0 <= j < len(chars) and chars[j].isdigit() for j in (i - 1, i + 1)):
            chars[i] = _LOOKALIKE_DIGIT[ch]
    t = "".join(chars)
    for _ in range(2):  # «8 7 0 1» → «8701»; twice so single-digit groups also join
        t = _SEPARATORS.sub("", t)
    return t


def has_phone(text: str | None) -> bool:
    """Platform rule: students don't post phone numbers in chats. Catches mangled numbers too
    ("+7 7Д01 234 56 78", "8 7 0 1 2 3 4 5 6 7 8", "восемь семь ноль один…"): after normalization a Kazakhstan
    mobile number, or 10 digits within 20 characters (at least 7 of them real), is a number."""
    if not text:
        return False
    if _KZ_MOBILE.search(normalize_for_phone_check(text)):
        return True
    pos = [i for i, ch in enumerate(text) if ch.isdigit() or (
        ch in _LOOKALIKE and any(0 <= j < len(text) and text[j].isdigit() for j in (i - 1, i + 1)))]
    return any(pos[i + 9] - pos[i] < 20 and sum(text[j].isdigit() for j in pos[i:i + 10]) >= 7
               for i in range(len(pos) - 9))


async def remove_member(db: AsyncSession, chat_id: int, user_id: int) -> None:
    m = await db.scalar(select(ChatMember).where(ChatMember.chat_id == chat_id, ChatMember.user_id == user_id))
    if m is not None and m.left_on is None:
        m.left_on = today()


async def ensure_group_chat(db: AsyncSession, group: Group) -> Chat:
    """ТЗ 8: a group chat is created automatically for every group: teacher + students."""
    if group.chat_id:
        chat = await db.get(Chat, group.chat_id)
        if chat:
            return chat
    chat = Chat(kind="group", title=group.name, group_id=group.id, branch_id=group.branch_id, last_message_at=now())
    db.add(chat)
    await db.flush()
    group.chat_id = chat.id
    await add_member(db, chat.id, group.teacher_id)
    return chat


async def sync_student_in_group_chat(db: AsyncSession, group: Group, student: Student, present: bool) -> None:
    if not student.user_id:
        return
    chat = await ensure_group_chat(db, group)
    if present:
        await add_member(db, chat.id, student.user_id)
    else:
        await remove_member(db, chat.id, student.user_id)


async def change_group_teacher(db: AsyncSession, group: Group, old_teacher_id: int) -> None:
    chat = await ensure_group_chat(db, group)
    if old_teacher_id != group.teacher_id:
        await remove_member(db, chat.id, old_teacher_id)
        await add_member(db, chat.id, group.teacher_id)


STAFF_CHAT_KEY = "staff:all"
STAFF_CHAT_TITLE = "Сотрудники One English"


async def _sync_members(db: AsyncSession, key: str, title: str, people: set[int]) -> tuple[Chat, int, int]:
    chat = await db.scalar(select(Chat).where(Chat.direct_key == key))
    if chat is None:
        chat = Chat(kind="group", title=title, direct_key=key, last_message_at=now())
        db.add(chat)
        await db.flush()
    elif chat.title != title:
        chat.title = title  # a branch was renamed
    members = {m.user_id: m for m in await db.scalars(select(ChatMember).where(ChatMember.chat_id == chat.id))}
    added = removed = 0
    for uid in people:
        m = members.get(uid)
        if m is None or m.left_on is not None:
            await add_member(db, chat.id, uid)
            added += 1
    for uid, m in members.items():
        if uid not in people and m.left_on is None:
            m.left_on = today()
            removed += 1
    return chat, added, removed


async def sync_staff_chat(db: AsyncSession) -> dict:
    """Owner, 15.12.2026: one common group chat of all the staff, and one per branch of its staff. Everyone working
    joins; a dismissed or archived employee leaves (his messages stay). Run by the minutely job every 10 minutes."""
    from app.models import Branch, UserBranch

    working = (User.kind == UserKind.STAFF, User.is_active.is_(True), User.archived_at.is_(None))
    chat, added, removed = await _sync_members(db, STAFF_CHAT_KEY, STAFF_CHAT_TITLE, set(await db.scalars(select(User.id).where(*working))))
    out = {"chat_id": chat.id, "added": added, "removed": removed, "branches": {}}
    for b in await db.scalars(select(Branch).where(Branch.archived_at.is_(None)).order_by(Branch.id)):
        people = set(await db.scalars(select(User.id).join(UserBranch, UserBranch.user_id == User.id).where(UserBranch.branch_id == b.id, *working)))
        c, a, r = await _sync_members(db, f"staff:branch:{b.id}", f"Сотрудники — {b.name}", people)
        c.branch_id = b.id
        out["branches"][b.id] = {"chat_id": c.id, "added": a, "removed": r}
    return out


NOTICE_KEY = "notify:"
NOTICE_TITLE = "One English — уведомления"
_SYSTEM_POSITION = "system:notices"


async def _system_sender(db: AsyncSession) -> User:
    """The sender of school notices in chats: a staff record that can never sign in (no password, inactive, archived),
    so it is in no staff chat, list of working staff or payroll."""
    u = await db.scalar(select(User).where(User.kind == UserKind.STAFF, User.position == _SYSTEM_POSITION).limit(1))
    if u is None:
        u = User(kind=UserKind.STAFF, full_name="One English", position=_SYSTEM_POSITION, is_active=False, archived_at=now())
        db.add(u)
        await db.flush()
    return u


def is_notice_chat(chat: Chat) -> bool:
    return bool(chat.direct_key and chat.direct_key.startswith(NOTICE_KEY))


async def school_notice(db: AsyncSession, user_id: int, text: str, branch_id: int | None = None) -> None:
    """Owner, 15.12.2026: the school never writes first in WhatsApp. Payments, absences, reminders and the like come
    to the parent or student as a message in the chat «One English — уведомления» (one per person, read only)."""
    from app.models import ChatMessage
    from app.services.realtime import publish

    key = f"{NOTICE_KEY}{user_id}"
    chat = await db.scalar(select(Chat).where(Chat.direct_key == key))
    if chat is None:
        chat = Chat(kind="group", title=NOTICE_TITLE, direct_key=key, branch_id=branch_id)
        db.add(chat)
        await db.flush()
        await add_member(db, chat.id, user_id)
    elif branch_id and chat.branch_id is None:
        chat.branch_id = branch_id
    sender = await _system_sender(db)
    msg = ChatMessage(chat_id=chat.id, sender_id=sender.id, at=now(), kind="text", text=text[:4000])
    db.add(msg)
    chat.last_message_at = msg.at
    await db.flush()
    await publish(f"user:{user_id}", {"type": "chat.message", "chat_id": chat.id, "message": {
        "id": msg.id, "chat_id": chat.id, "sender_id": sender.id, "sender_name": sender.full_name, "sender_kind": sender.kind,
        "sender_position": None, "at": msg.at.isoformat(), "kind": "text", "text": msg.text, "file_url": None, "file_name": None,
        "pinned": False, "edited": False, "hidden": False}})
