"""Owner, 15.12.2026: the school never writes first in WhatsApp. Notices go to the app chat «One English — уведомления»."""
from datetime import timedelta

from sqlalchemy import func, select

from app.services.clock import now
from tests.test_core_learning import _setup, _student


async def test_notices_go_to_the_app_chat_not_whatsapp(client, db, owner_h, monkeypatch):
    from app.core.security import hash_password
    from app.models import (Chat, ChatMessage, Conversation, ExternalContact, Notification, OutboundMessage, Student,
                            StudentGuardian, User)
    from app.models import Role, UserRole
    from app.models.identity import UserKind
    from app.services import meta, messaging, wa_bridge
    from tests.conftest import PASSWORD, login

    calls = []

    async def no_wa(*a, **k):
        calls.append(a)
        return meta.SendResult(True)
    monkeypatch.setattr(meta, "wa_send_text", no_wa)
    monkeypatch.setattr(meta, "wa_send_template", no_wa)
    monkeypatch.setattr(wa_bridge, "send_text", no_wa)

    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Чат Арман", "+77052238511")
    p = User(kind=UserKind.PARENT, phone="+77052238531", full_name="Чат Мама", password_hash=hash_password(PASSWORD))
    db.add(p)
    await db.flush()
    db.add(StudentGuardian(student_id=s["id"], user_id=p.id, relation="mother", whatsapp="+77052238531"))
    db.add(UserRole(user_id=p.id, role_id=await db.scalar(select(Role.id).where(Role.code == "parent"))))
    await db.commit()

    r = await client.post("/api/payments", headers=owner_h, json={"student_id": s["id"], "lessons": 8, "method": "cash"})
    assert r.status_code == 201, r.text
    assert calls == []
    assert await db.scalar(select(func.count()).select_from(OutboundMessage)) == 0
    chat = await db.scalar(select(Chat).where(Chat.direct_key == f"notify:{p.id}"))
    assert chat is not None and chat.title == "One English — уведомления" and chat.branch_id == bid
    texts = list(await db.scalars(select(ChatMessage.text).where(ChatMessage.chat_id == chat.id)))
    assert len(texts) == 1 and "Чат" in texts[0]
    assert await db.scalar(select(Notification.id).where(Notification.user_id == p.id, Notification.kind == "payment"))

    ph = await login(client, "+77052238531")
    r = await client.get("/api/chats", headers=ph)
    assert r.status_code == 200, r.text
    mine = [c for c in r.json() if c["id"] == chat.id]
    assert mine and mine[0]["notice"] is True and mine[0]["unread"] == 1
    msgs = (await client.get(f"/api/chats/{chat.id}/messages", headers=ph)).json()
    items = msgs["items"] if isinstance(msgs, dict) else msgs
    assert items[-1]["sender_name"] == "One English" and items[-1]["sender_position"] is None
    r = await client.post(f"/api/chats/{chat.id}/messages", headers=ph, json={"text": "Спасибо"})
    assert r.status_code == 403
    # a second notice lands in the same chat; the sender never shows among working staff
    st = await db.get(Student, s["id"])
    assert await messaging.notify_guardians(db, st, "pay_reminder", {"left": 2}) >= 1
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(Chat).where(Chat.direct_key == f"notify:{p.id}")) == 1
    sender = await db.scalar(select(User).where(User.full_name == "One English"))
    assert sender.is_active is False and sender.archived_at is not None and sender.password_hash is None

    # old failed WhatsApp messages are never retried
    db.add(OutboundMessage(channel="whatsapp", to_phone="+77052238531", body="старое", status="failed", attempts=1, variables={}))
    await db.commit()
    assert await messaging.retry_failed(db) == 0 and calls == []

    # the inbox answers only a client who wrote: a chat started from the phone is not answered first from the site
    c = ExternalContact(channel="whatsapp", external_id="77052238599", phone="+77052238599")
    db.add(c)
    await db.flush()
    conv = Conversation(contact_id=c.id, channel="whatsapp", branch_id=bid, last_message_at=now() - timedelta(minutes=5))
    db.add(conv)
    await db.commit()
    r = await client.post(f"/api/inbox/conversations/{conv.id}/messages", headers=owner_h, json={"text": "Здравствуйте"})
    assert r.status_code == 409 and "первыми не пишем" in r.json()["detail"]
    assert calls == []
