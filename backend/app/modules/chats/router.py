import asyncio
import json
import logging
import mimetypes
import secrets

from fastapi import APIRouter, File, HTTPException, Path, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.core.audit import write_audit
from app.core.db import SessionLocal
from app.core.deps import DB, Actor, CurrentActor, ensure_staff_mfa, require
from app.core.errors import bad_request, forbidden, not_found
from app.core.kv import get_kv
from app.core.permissions import NETWORK
from app.core.ratelimit import hit
from app.core.schemas import In
from app.models import Chat, ChatBlock, ChatMember, ChatMessage, Group, GroupMember, Notification, Student, StudentGuardian, User, UserBranch
from app.models.identity import UserKind
from app.services import chats as policy
from app.services.access import ensure_user_access
from app.services import files
from app.services.clock import now
from app.services.realtime import ends_session, publish, subscribe

log = logging.getLogger("chats")
WS_RECHECK_S = 30
router = APIRouter(tags=["chats"])


class ChatOut(BaseModel):
    id: int
    kind: str
    title: str
    group_id: int | None
    unread: int
    last_message: dict | None
    other_user: dict | None = None
    members: int = 0
    about_student_id: int | None = None
    notice: bool = False  # «One English — уведомления»: school notices, read only


class MessageOut(BaseModel):
    id: int
    chat_id: int
    sender_id: int
    sender_name: str | None
    sender_kind: str | None
    sender_position: str | None = None
    at: str
    kind: str
    text: str | None
    file_url: str | None
    file_name: str | None
    pinned: bool
    edited: bool
    hidden: bool = False


def _msg(m: ChatMessage, users: dict[int, User], show_hidden: bool = False) -> MessageOut:
    u = users.get(m.sender_id)
    hidden = m.hidden_at is not None
    return MessageOut(id=m.id, chat_id=m.chat_id, sender_id=m.sender_id, sender_name=u.full_name if u else None,
                      sender_kind=u.kind if u else None,
                      sender_position=u.position if u and u.kind == UserKind.STAFF and not (u.position or "").startswith("system:") else None, at=m.at.isoformat(), kind=m.kind,
                      text=None if hidden and not show_hidden else m.text,
                      file_url=None if hidden and not show_hidden else files.signed_url(m.file_url, name=m.file_name),
                      file_name=m.file_name, pinned=m.pinned, edited=m.edited_at is not None, hidden=hidden)


async def _member(db: DB, chat_id: int, user_id: int) -> ChatMember | None:
    return await db.scalar(select(ChatMember).where(ChatMember.chat_id == chat_id, ChatMember.user_id == user_id,
                                                    ChatMember.left_on.is_(None)))


async def _blocked_by(db: DB, user_id: int) -> set[int]:
    """Users this person blocked: their messages are not shown to them (App Store guideline 1.2)."""
    return set((await db.scalars(select(ChatBlock.blocked_user_id).where(ChatBlock.user_id == user_id))).all())


def _not_from(blocked: set[int]):
    return ChatMessage.sender_id.not_in(blocked) if blocked else ChatMessage.id.is_not(None)


async def _kinds(db: DB, user_id: int):
    """Older notices of kinds the person no longer gets (sales, owner 17.12.2026) are not shown or counted."""
    from app.services.messaging import only_kinds

    allowed = await only_kinds(db, user_id)
    return Notification.kind.in_(allowed) if allowed is not None else Notification.id.is_not(None)


async def unread_counts(db: DB, user_id: int) -> tuple[int, int]:
    """(unread notifications, unread chat messages): the tab badges, and the number on the app icon in pushes."""
    notes = await db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == user_id, Notification.read_at.is_(None), await _kinds(db, user_id)))
    chats = await db.scalar(select(func.count()).select_from(ChatMessage).join(
        ChatMember, (ChatMember.chat_id == ChatMessage.chat_id) & (ChatMember.user_id == user_id) & ChatMember.left_on.is_(None))
        .where(ChatMessage.id > func.coalesce(ChatMember.last_read_id, 0), ChatMessage.sender_id != user_id,
               ChatMessage.hidden_at.is_(None), _not_from(await _blocked_by(db, user_id))))
    return notes or 0, chats or 0


async def _can_monitor(actor: Actor, chat: Chat) -> bool:
    if not actor.can("chats", "monitor"):
        return False
    return actor.scope("chats", "monitor") == NETWORK or (chat.branch_id in actor.branch_ids)


async def _chat_out(db: DB, chat: Chat, me: int, member: ChatMember | None, blocked: set[int] | None = None) -> ChatOut:
    blocked = blocked or set()
    last = await db.scalar(select(ChatMessage).where(ChatMessage.chat_id == chat.id, ChatMessage.hidden_at.is_(None),
                                                     _not_from(blocked))
                           .order_by(ChatMessage.id.desc()).limit(1))
    unread = 0
    if member:
        unread = await db.scalar(select(func.count()).select_from(ChatMessage).where(
            ChatMessage.chat_id == chat.id, ChatMessage.id > (member.last_read_id or 0), ChatMessage.sender_id != me,
            ChatMessage.hidden_at.is_(None), _not_from(blocked)))
    other = None
    title = chat.title or ""
    if chat.kind == "direct":
        oid = await db.scalar(select(ChatMember.user_id).where(ChatMember.chat_id == chat.id, ChatMember.user_id != me))
        ou = await db.get(User, oid) if oid else None
        if ou:
            other = {"id": ou.id, "full_name": ou.full_name, "kind": ou.kind, "position": ou.position}
            title = ou.full_name
    members = await db.scalar(select(func.count()).select_from(ChatMember).where(ChatMember.chat_id == chat.id,
                                                                                   ChatMember.left_on.is_(None)))
    sender = await db.get(User, last.sender_id) if last else None
    return ChatOut(id=chat.id, kind=chat.kind, title=title, group_id=chat.group_id, unread=unread, other_user=other,
                   members=members, about_student_id=chat.about_student_id, notice=policy.is_notice_chat(chat),
                   last_message={"text": last.text or ("Файл" if last.file_url else ""), "at": last.at.isoformat(),
                                 "sender": sender.full_name if sender else None} if last else None)


@router.get("/chats", response_model=list[ChatOut])
async def my_chats(db: DB, actor: Actor = require("chats", "use")) -> list[ChatOut]:
    rows = (await db.execute(
        select(Chat, ChatMember).join(ChatMember, ChatMember.chat_id == Chat.id)
        .where(ChatMember.user_id == actor.id, ChatMember.left_on.is_(None))
        .order_by(Chat.last_message_at.desc().nulls_last()).limit(300)
    )).all()
    blocked = await _blocked_by(db, actor.id)
    out = [await _chat_out(db, c, actor.id, m, blocked) for c, m in rows]
    if actor.user.kind == UserKind.PARENT:
        # A parent with several children: a direct chat without a child is about the one child this person teaches.
        kids = list((await db.scalars(select(StudentGuardian.student_id).where(StudentGuardian.user_id == actor.id))).all())
        for c in out:
            if c.about_student_id is None and c.other_user and c.other_user["kind"] == UserKind.STAFF and len(kids) > 1:
                taught = set((await db.scalars(select(GroupMember.student_id).join(Group, Group.id == GroupMember.group_id).where(
                    Group.teacher_id == c.other_user["id"], GroupMember.student_id.in_(kids),
                    GroupMember.left_on.is_(None)))).all())
                if len(taught) == 1:
                    c.about_student_id = taught.pop()
            elif c.about_student_id is None and len(kids) == 1:
                c.about_student_id = kids[0]
    return out


@router.get("/chats/contacts")
async def contacts(db: DB, actor: Actor = require("chats", "use"), q: str | None = None) -> list[dict]:
    """People I'm allowed to start a direct chat with."""
    me = actor.user
    cand: set[int] = set()
    if me.kind == UserKind.STAFF:
        if actor.can("chats", "message_staff"):
            branch_users = select(UserBranch.user_id).where(UserBranch.branch_id.in_(actor.branch_ids or {-1}))
            cand |= set((await db.scalars(branch_users)).all())
        student_ids = []
        for action in ("message_students", "message_parents"):
            if not actor.can("chats", action):
                continue
            scope = actor.scope("chats", action)
            sq = select(Student.id).where(Student.archived_at.is_(None))
            if scope == "own":
                sq = sq.where(Student.id.in_(select(GroupMember.student_id).join(Group, Group.id == GroupMember.group_id)
                                             .where(Group.teacher_id == me.id, GroupMember.left_on.is_(None))))
            elif scope == "branch":
                sq = sq.where(Student.branch_id.in_(actor.branch_ids or {-1}))
            student_ids = list((await db.scalars(sq.limit(2000))).all())
            if action == "message_students":
                cand |= {u for u in (await db.scalars(select(Student.user_id).where(Student.id.in_(student_ids)))).all() if u}
            else:
                cand |= set((await db.scalars(select(StudentGuardian.user_id).where(StudentGuardian.student_id.in_(student_ids)))).all())
    else:
        kids = await policy._students_of_user(db, me)
        kid_ids = [k.id for k in kids]
        teachers = await db.scalars(select(Group.teacher_id).join(GroupMember, GroupMember.group_id == Group.id)
                                    .where(GroupMember.student_id.in_(kid_ids), GroupMember.left_on.is_(None)))
        cand |= set(teachers.all())
        branch_staff = await db.scalars(select(UserBranch.user_id).where(UserBranch.branch_id.in_({k.branch_id for k in kids} or {-1})))
        cand |= set(branch_staff.all())
        if me.kind == UserKind.PARENT:
            cand |= {k.user_id for k in kids if k.user_id}
    cand.discard(me.id)
    out = []
    users = list(await db.scalars(select(User).where(User.id.in_(cand), User.is_active.is_(True), User.archived_at.is_(None))
                                  .order_by(User.full_name).limit(500)))
    for u in users:
        if q and q.lower() not in u.full_name.lower():
            continue
        ok, _ = await policy.direct_allowed(db, me, u)
        if ok:
            out.append({"id": u.id, "full_name": u.full_name, "kind": u.kind, "position": u.position,
                        "subtitle": await _subtitle(db, u)})
        if len(out) >= 200:
            break
    return out


async def _subtitle(db: DB, u: User) -> str:
    """Tells two «Дана» apart in the picker: role plus group or child."""
    if u.kind == UserKind.STAFF:
        return u.position or "Сотрудник"
    kids = await policy._students_of_user(db, u)
    if u.kind == UserKind.PARENT:
        return "Родитель: " + ", ".join(k.full_name.split(" ")[0] for k in kids[:3]) if kids else "Родитель"
    groups = (await db.scalars(select(Group.name).join(GroupMember, GroupMember.group_id == Group.id)
                               .where(GroupMember.student_id.in_([k.id for k in kids] or [-1]), GroupMember.left_on.is_(None)))).all()
    return "Ученик" + (f", {', '.join(groups)}" if groups else "")


class DirectIn(In):
    user_id: int = Field(ge=1)
    about_student_id: int | None = Field(default=None, ge=1)


async def _about_ok(db: DB, student_id: int, people: list[User]) -> bool:
    """QA H-1: a chat can be «about» a child only if that child is one of the people in it or their own child."""
    for u in people:
        if u.kind == UserKind.STUDENT and await db.scalar(select(Student.id).where(Student.id == student_id, Student.user_id == u.id)):
            return True
        if u.kind == UserKind.PARENT and await db.scalar(select(StudentGuardian.id).where(
                StudentGuardian.student_id == student_id, StudentGuardian.user_id == u.id)):
            return True
    return False


@router.post("/chats/direct", response_model=ChatOut)
async def open_direct(body: DirectIn, db: DB, actor: Actor = require("chats", "use")) -> ChatOut:
    other = await db.get(User, body.user_id)
    if other is None or not other.is_active or other.archived_at:
        raise not_found("Пользователь")
    ok, reason = await policy.direct_allowed(db, actor.user, other)
    if not ok:
        await write_audit(db, actor_id=actor.id, action="chat.denied", entity="user", entity_id=other.id, ip=actor.ip, note=reason)
        await db.commit()
        raise forbidden(reason)
    if body.about_student_id is not None and not await _about_ok(db, body.about_student_id, [actor.user, other]):
        raise bad_request("Этот ученик не связан с участниками чата")
    key = policy.direct_key(actor.id, other.id)
    chat = await db.scalar(select(Chat).where(Chat.direct_key == key))
    if chat is None:
        staff = actor.user if actor.is_staff else other
        branch = await db.scalar(select(UserBranch.branch_id).where(UserBranch.user_id == staff.id).limit(1))
        chat = Chat(kind="direct", direct_key=key, branch_id=branch, about_student_id=body.about_student_id, last_message_at=now())
        db.add(chat)
        await db.flush()
        await policy.add_member(db, chat.id, actor.id)
        await policy.add_member(db, chat.id, other.id)
        await db.commit()
    return await _chat_out(db, chat, actor.id, await _member(db, chat.id, actor.id), await _blocked_by(db, actor.id))


async def _open_chat(db: DB, actor: Actor, chat_id: int) -> tuple[Chat, ChatMember | None]:
    chat = await db.get(Chat, chat_id)
    if chat is None:
        raise not_found("Чат")
    m = await _member(db, chat.id, actor.id)
    if m is None and not await _can_monitor(actor, chat):
        raise not_found("Чат")
    return chat, m


@router.get("/chats/{chat_id}/messages", response_model=list[MessageOut])
async def chat_messages(chat_id: int, db: DB, actor: Actor = require("chats", "use"), before_id: int | None = None,
                        after_id: int | None = None, limit: int = Query(50, ge=1, le=200)) -> list[MessageOut]:
    chat, m = await _open_chat(db, actor, chat_id)
    monitoring = m is None
    q = select(ChatMessage).where(ChatMessage.chat_id == chat.id)
    if not monitoring:
        q = q.where(_not_from(await _blocked_by(db, actor.id)))
    if before_id:
        q = q.where(ChatMessage.id < before_id)
    if after_id:
        q = q.where(ChatMessage.id > after_id)
    rows = list(await db.scalars(q.order_by(ChatMessage.id.desc()).limit(limit)))
    users = {u.id: u for u in await db.scalars(select(User).where(User.id.in_({r.sender_id for r in rows})))} if rows else {}
    if monitoring:
        # Quality-control viewing is read-only and every view is logged.
        await write_audit(db, actor_id=actor.id, action="chat.monitor_view", entity="chat", entity_id=chat.id,
                          branch_id=chat.branch_id, ip=actor.ip)
        await db.commit()
    elif rows and not before_id:
        m.last_read_id = max(m.last_read_id or 0, rows[0].id)
        await db.commit()
    return [_msg(r, users, show_hidden=monitoring) for r in reversed(rows)]


class SendIn(In):
    text: str | None = Field(default=None, max_length=4000)
    file_key: str | None = Field(default=None, max_length=64)
    file_name: str | None = Field(default=None, max_length=255)
    kind: str = Field(default="text", pattern="^(text|image|file|voice)$")


@router.post("/chats/{chat_id}/messages", response_model=MessageOut, status_code=201)
async def send(chat_id: int, body: SendIn, db: DB, actor: Actor = require("chats", "use")) -> MessageOut:
    chat, m = await _open_chat(db, actor, chat_id)
    if m is None:
        raise forbidden("Просмотр чата только для чтения")
    await ensure_user_access(db, actor.user)
    if not (body.text and body.text.strip()) and not body.file_key:
        raise bad_request("Пустое сообщение")
    if body.file_key and not files.path_of(body.file_key):
        raise bad_request("Файл не найден")
    if body.file_name and not body.file_key:
        raise bad_request("Имя файла без файла")
    if actor.user.kind == UserKind.STUDENT and (policy.has_phone(body.text) or policy.has_phone(body.file_name)):
        raise bad_request("Ученики не отправляют номера телефонов в чатах (правила школы)")
    await hit(f"chat-send:{actor.id}", 60, 60)
    if policy.is_notice_chat(chat):
        raise forbidden("В этот чат приходят уведомления школы, ответить в нём нельзя")
    if chat.kind == "direct":
        # Rules can change (a student leaves a group): re-check on every send.
        oid = await db.scalar(select(ChatMember.user_id).where(ChatMember.chat_id == chat.id, ChatMember.user_id != actor.id))
        other = await db.get(User, oid) if oid else None
        ok, reason = (await policy.direct_allowed(db, actor.user, other)) if other else (False, "Собеседник недоступен")
        if not ok:
            raise forbidden(reason)
        block = await db.scalar(select(ChatBlock).where(or_(
            (ChatBlock.user_id == actor.id) & (ChatBlock.blocked_user_id == other.id),
            (ChatBlock.user_id == other.id) & (ChatBlock.blocked_user_id == actor.id))).limit(1))
        if block is not None:
            raise forbidden("Вы заблокировали этого пользователя. Разблокировать можно в профиле"
                            if block.user_id == actor.id else "Переписка с этим пользователем недоступна")
    msg = ChatMessage(chat_id=chat.id, sender_id=actor.id, at=now(), kind=body.kind, text=(body.text or "").strip() or None,
                      file_url=body.file_key, file_name=body.file_name)
    db.add(msg)
    chat.last_message_at = msg.at
    await db.flush()
    m.last_read_id = msg.id
    await db.commit()
    out = _msg(msg, {actor.id: actor.user})
    await _broadcast(db, chat.id, {"type": "chat.message", "chat_id": chat.id, "message": out.model_dump()}, sender_id=actor.id)
    return out


async def _broadcast(db: DB, chat_id: int, event: dict, sender_id: int | None = None) -> None:
    members = (await db.scalars(select(ChatMember.user_id).where(ChatMember.chat_id == chat_id, ChatMember.left_on.is_(None)))).all()
    skip: set[int] = set()
    if sender_id is not None:  # people who blocked the sender do not get the message live either
        skip = set((await db.scalars(select(ChatBlock.user_id).where(ChatBlock.blocked_user_id == sender_id,
                                                                     ChatBlock.user_id.in_(members)))).all())
    for uid in members:
        if uid not in skip:
            await publish(f"user:{uid}", event)


@router.post("/chats/{chat_id}/read", status_code=204)
async def mark_read(chat_id: int, db: DB, actor: Actor = require("chats", "use")) -> None:
    chat, m = await _open_chat(db, actor, chat_id)
    if m:
        m.last_read_id = await db.scalar(select(func.max(ChatMessage.id)).where(ChatMessage.chat_id == chat.id)) or 0
        await db.commit()


@router.post("/chat-messages/{message_id}/pin", response_model=MessageOut)
async def pin(message_id: int, db: DB, actor: Actor = require("chats", "pin")) -> MessageOut:
    msg = await db.get(ChatMessage, message_id)
    if msg is None:
        raise not_found("Сообщение")
    chat, m = await _open_chat(db, actor, msg.chat_id)
    if m is None or chat.kind != "group":
        raise forbidden("Закреплять можно в своём групповом чате")
    msg.pinned = not msg.pinned
    await db.commit()
    out = _msg(msg, {u.id: u for u in [await db.get(User, msg.sender_id)] if u})
    await _broadcast(db, chat.id, {"type": "chat.pinned", "chat_id": chat.id, "message": out.model_dump()})
    return out


@router.get("/chats/{chat_id}/pinned", response_model=list[MessageOut])
async def pinned(chat_id: int, db: DB, actor: Actor = require("chats", "use")) -> list[MessageOut]:
    chat, m = await _open_chat(db, actor, chat_id)
    blocked = await _blocked_by(db, actor.id) if m else set()
    rows = list(await db.scalars(select(ChatMessage).where(ChatMessage.chat_id == chat.id, ChatMessage.pinned.is_(True),
                                                           ChatMessage.hidden_at.is_(None), _not_from(blocked))
                                 .order_by(ChatMessage.id.desc())))
    users = {u.id: u for u in await db.scalars(select(User).where(User.id.in_({r.sender_id for r in rows})))} if rows else {}
    return [_msg(r, users) for r in rows]


@router.delete("/chat-messages/{message_id}", status_code=204)
async def hide(message_id: int, db: DB, actor: Actor = require("chats", "use")) -> None:
    """Members can hide their own message; it stays stored for quality control (ТЗ 8)."""
    msg = await db.get(ChatMessage, message_id)
    if msg is None or msg.sender_id != actor.id:
        raise not_found("Сообщение")
    msg.hidden_at = now()
    await db.commit()
    await _broadcast(db, msg.chat_id, {"type": "chat.hidden", "chat_id": msg.chat_id, "message_id": msg.id})


# ---------- blocking (App Store guideline 1.2) ----------
class BlockIn(In):
    user_id: int = Field(ge=1)


def _block_out(b: ChatBlock, u: User) -> dict:
    return {"id": u.id, "full_name": u.full_name, "kind": u.kind, "position": u.position if u.kind == UserKind.STAFF else None,
            "at": b.at.isoformat()}


@router.get("/chats/blocks")
async def my_blocks(db: DB, actor: Actor = require("chats", "use")) -> list[dict]:
    rows = (await db.execute(select(ChatBlock, User).join(User, User.id == ChatBlock.blocked_user_id)
                             .where(ChatBlock.user_id == actor.id).order_by(ChatBlock.id.desc()))).all()
    return [_block_out(b, u) for b, u in rows]


@router.post("/chats/blocks", status_code=201)
async def block_user(body: BlockIn, db: DB, actor: Actor = require("chats", "use")) -> dict:
    """Only someone met in a chat can be blocked; the school sees the block in the action log."""
    if body.user_id == actor.id:
        raise bad_request("Нельзя заблокировать себя")
    other = await db.get(User, body.user_id)
    mine = select(ChatMember.chat_id).where(ChatMember.user_id == actor.id, ChatMember.left_on.is_(None))
    shared = await db.scalar(select(ChatMember.id).where(ChatMember.user_id == body.user_id, ChatMember.chat_id.in_(mine)).limit(1))
    if other is None or shared is None:
        raise not_found("Пользователь")
    b = await db.scalar(select(ChatBlock).where(ChatBlock.user_id == actor.id, ChatBlock.blocked_user_id == other.id))
    if b is None:
        b = ChatBlock(user_id=actor.id, blocked_user_id=other.id, at=now())
        db.add(b)
        await write_audit(db, actor_id=actor.id, action="chat.block", entity="user", entity_id=other.id, ip=actor.ip,
                          note=other.full_name)
        await db.commit()
    return _block_out(b, other)


@router.delete("/chats/blocks/{user_id}", status_code=204)
async def unblock_user(user_id: int, db: DB, actor: Actor = require("chats", "use")) -> None:
    b = await db.scalar(select(ChatBlock).where(ChatBlock.user_id == actor.id, ChatBlock.blocked_user_id == user_id))
    if b is not None:
        await db.delete(b)
        await write_audit(db, actor_id=actor.id, action="chat.unblock", entity="user", entity_id=user_id, ip=actor.ip)
        await db.commit()


@router.get("/chats/monitor", response_model=list[ChatOut])
async def monitor_list(db: DB, actor: Actor = require("chats", "monitor"), branch_id: int | None = None,
                       kind: str | None = None) -> list[ChatOut]:
    q = select(Chat)
    if actor.scope("chats", "monitor") != NETWORK:
        q = q.where(Chat.branch_id.in_(actor.branch_ids or {-1}))
    if branch_id:
        q = q.where(Chat.branch_id == branch_id)
    if kind:
        q = q.where(Chat.kind == kind)
    rows = list(await db.scalars(q.order_by(Chat.last_message_at.desc().nulls_last()).limit(200)))
    out = []
    for c in rows:
        o = await _chat_out(db, c, actor.id, None)
        if c.kind == "direct":
            names = (await db.scalars(select(User.full_name).join(ChatMember, ChatMember.user_id == User.id)
                                      .where(ChatMember.chat_id == c.id))).all()
            o.title, o.other_user = " ↔ ".join(names), None
        out.append(o)
    return out


# ---------- files ----------
@router.post("/files", status_code=201)
async def upload(db: DB, actor: CurrentActor, file: UploadFile = File(...)) -> dict:
    ensure_staff_mfa(actor)
    await ensure_user_access(db, actor.user)
    await hit(f"upload:{actor.id}", 30, 300)
    data = await file.read(files.max_bytes() + 1)
    ctype = (file.content_type or "").split(";")[0].strip()
    if err := files.check(ctype, data):
        raise HTTPException(413, err) if len(data) > files.max_bytes() else bad_request(err)
    name = (file.filename or "файл")[:255]
    if actor.user.kind == UserKind.STUDENT and policy.has_phone(name):
        raise bad_request("Ученики не отправляют номера телефонов в чатах (правила школы)")
    key = files.save(data, ctype)
    return {"key": key, "url": files.signed_url(key, name=name), "name": name, "size": len(data)}


@router.get("/files/{key}")
async def download(key: str = Path(max_length=80), exp: int = Query(ge=0, le=2**62), sig: str = Query(max_length=64),
                   name: str = Query("", max_length=200)):
    if not files.verify(key, exp, sig, name):
        raise HTTPException(403, "Ссылка устарела")
    path = files.path_of(key)
    if path is None:
        raise not_found("Файл")
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    inline = ctype.startswith(("image/", "audio/", "video/")) or ctype == "application/pdf"
    # Always a Content-Disposition with a file name (QA C-11); documents are never rendered inline.
    return FileResponse(path, media_type=ctype, filename=files.download_name(key, name),
                        content_disposition_type="inline" if inline else "attachment",
                        headers={"Cache-Control": "private, max-age=600", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; sandbox"})


# ---------- notifications ----------
@router.get("/notifications")
async def my_notifications(db: DB, actor: CurrentActor, limit: int = Query(30, ge=1, le=100)) -> dict:
    ensure_staff_mfa(actor)  # QA H-5: nothing but 2FA setup before the second factor
    only = await _kinds(db, actor.id)
    rows = await db.scalars(select(Notification).where(Notification.user_id == actor.id, only).order_by(Notification.id.desc()).limit(limit))
    unread = await db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == actor.id,
                                                                                  Notification.read_at.is_(None), only))
    return {"unread": unread, "items": [{"id": n.id, "at": n.at, "kind": n.kind, "title": n.title, "body": n.body,
                                         "link": n.link, "read": n.read_at is not None} for n in rows]}


@router.post("/notifications/read-all", status_code=204)
async def read_all(db: DB, actor: CurrentActor) -> None:
    ensure_staff_mfa(actor)  # QA H-5: nothing but 2FA setup before the second factor
    for n in await db.scalars(select(Notification).where(Notification.user_id == actor.id, Notification.read_at.is_(None))):
        n.read_at = now()
    await db.commit()


@router.get("/counters")
async def counters(db: DB, actor: CurrentActor) -> dict:
    """Badge numbers for the sidebar."""
    ensure_staff_mfa(actor)  # QA H-5: nothing but 2FA setup before the second factor
    notes, chats = await unread_counts(db, actor.id)
    out = {"notifications": notes}
    if actor.can("chats", "use"):
        out["chats"] = chats
    if actor.can("inbox", "view"):
        from app.models import Conversation
        from app.modules.inbox.router import conv_filter

        out["inbox"] = await db.scalar(select(func.count()).select_from(Conversation).where(conv_filter(actor), Conversation.unread > 0))
    if actor.can("crm", "view"):
        from app.models import Lead, LeadStage
        from app.modules.crm.service import lead_filter

        # New leads nobody has answered yet: the number sales must bring to zero (ТЗ 9: reply within the hour).
        out["crm"] = await db.scalar(select(func.count()).select_from(Lead).join(LeadStage, LeadStage.id == Lead.stage_id)
                                     .where(lead_filter(actor), Lead.archived_at.is_(None), LeadStage.code == "new"))
    if actor.can("tasks", "view"):
        from app.models import Task, TaskAssignee
        from app.models.work import TaskStatus

        out["tasks"] = await db.scalar(select(func.count()).select_from(Task).join(TaskAssignee, TaskAssignee.task_id == Task.id)
                                       .where(TaskAssignee.user_id == actor.id, Task.archived_at.is_(None),
                                              Task.status.in_((TaskStatus.NEW, TaskStatus.IN_PROGRESS))))
    return out


# ---------- websocket ----------
@router.post("/ws/ticket")
async def ws_ticket(actor: CurrentActor) -> dict:
    """A one-time, 30-second ticket: the access token never goes into a URL."""
    ensure_staff_mfa(actor)
    t = secrets.token_urlsafe(24)
    await get_kv().set(f"ws:{t}", f"{actor.id}:{actor.session_id}", 30)
    return {"ticket": t}


async def _session_alive(user_id: int, session_id: int) -> bool:
    from app.models import AuthSession

    async with SessionLocal() as db:
        sess = await db.get(AuthSession, session_id)
        user = await db.get(User, user_id)
        return bool(sess and user and sess.user_id == user.id and sess.is_live(now()) and user.is_active
                    and user.archived_at is None)


@router.websocket("/ws")
async def ws(websocket: WebSocket, ticket: str):
    kv = get_kv()
    value = await kv.get(f"ws:{ticket}")
    await kv.delete(f"ws:{ticket}")
    if not value:
        await websocket.close(code=4401)
        return
    uid, sid = (int(x) for x in value.split(":"))
    if not await _session_alive(uid, sid):
        await websocket.close(code=4401)
        return
    async with SessionLocal() as db:
        user = await db.get(User, uid)
        from app.core.deps import load_actor

        actor = await load_actor(db, user, 0, True, "")
        channels = [f"user:{user.id}"]
        if actor.can("inbox", "view"):
            scope = actor.scope("inbox", "view")
            from app.models import Branch

            branches = actor.branch_ids if scope != NETWORK else set((await db.scalars(select(Branch.id))).all())
            channels += [f"inbox:branch:{b}" for b in branches]
    await websocket.accept()
    pubsub = await subscribe(channels)
    try:
        async def pump():
            async for item in pubsub.listen():
                if item.get("type") != "message":
                    continue
                try:
                    event = json.loads(item["data"])
                except ValueError:
                    continue
                if event.get("type") == "session.ended":
                    # Logout / password change / archive close the socket at once (QA C-5); not forwarded.
                    if ends_session(event, sid):
                        await websocket.close(code=4401)
                        return
                    continue
                await websocket.send_text(item["data"])

        async def keepalive():
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))

        async def watchdog():
            # Belt and braces: re-check the session on a timer, even if an event was missed or the client is silent.
            while True:
                await asyncio.sleep(WS_RECHECK_S)
                if not await _session_alive(uid, sid):
                    await websocket.close(code=4401)
                    return

        done, pending = await asyncio.wait([asyncio.create_task(pump()), asyncio.create_task(keepalive()),
                                            asyncio.create_task(watchdog())], return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in done:
            # Read the result so a client disconnect (e.g. 1012 on restart) is not logged as "never retrieved".
            if not t.cancelled() and t.exception() is not None and not isinstance(t.exception(), WebSocketDisconnect):
                log.warning("chat socket task failed: %r", t.exception())
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe()
        await pubsub.aclose()


__all__ = ["router", "or_"]
