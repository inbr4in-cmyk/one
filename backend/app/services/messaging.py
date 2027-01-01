"""Outbound WhatsApp + in-app notifications with a delivery log and retries (ТЗ 7.2)."""

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.compliance import MessageTemplate, Notification, OutboundMessage
from app.models.identity import User
from app.models.learning import Student, StudentGuardian
from app.services import meta

MAX_ATTEMPTS = 3
_VAR = re.compile(r"\{(\w+)\}")


def render(body: str, variables: dict) -> str:
    return _VAR.sub(lambda m: str(variables.get(m.group(1), m.group(0))), body)


def template_params(body: str, variables: dict) -> list[str]:
    """Values for the Meta template's {{1}}, {{2}}... in the order the {var}s appear in our text."""
    return [str(variables.get(k, "")) for k in _VAR.findall(body)]


async def _deliver(msg: OutboundMessage, text: str) -> None:
    msg.attempts += 1
    wa = (msg.variables or {}).get("wa_template")
    if wa:  # approved Meta template: allowed outside the 24 h window
        res = await meta.wa_send_template(msg.to_phone or "", wa["name"], wa["locale"], wa["params"])
    else:
        res = await meta.wa_send_text(msg.to_phone or "", text)
    if res.ok:
        msg.status, msg.external_id, msg.error = "sent", res.external_id, None
    else:
        msg.status, msg.error = "failed", res.error


async def send_whatsapp_text(
    db: AsyncSession,
    phone: str,
    text: str,
    *,
    template_code: str | None = None,
    to_user_id: int | None = None,
    sensitive: bool = False,
    ref: tuple[str, int] | None = None,
    wa_template: dict | None = None,
) -> OutboundMessage:
    """wa_template = {"name", "locale", "params"}: send the approved Meta template instead of free text."""
    msg = OutboundMessage(
        channel="whatsapp",
        template_code=template_code,
        to_user_id=to_user_id,
        to_phone=phone,
        # One-time codes are never stored in the log.
        body="[скрыто]" if sensitive else text,
        variables={"wa_template": wa_template} if wa_template else {},
        ref_type=ref[0] if ref else None,
        ref_id=ref[1] if ref else None,
    )
    db.add(msg)
    await _deliver(msg, text)
    return msg


async def send_login_code(db: AsyncSession, phone: str, code: str, *, to_user_id: int, locale: str = "ru") -> OutboundMessage:
    """Login code: through the Authentication template when one is configured, else plain text. Never stored."""
    from app.core.config import get_settings

    msg = OutboundMessage(channel="whatsapp", template_code="otp", to_user_id=to_user_id, to_phone=phone, body="[скрыто]",
                          variables={})
    db.add(msg)
    msg.attempts += 1
    name = get_settings().wa_otp_template
    res = (await meta.wa_send_auth_code(phone, name, locale, code) if name
           else await meta.wa_send_text(phone, f"One English: код для входа {code}. Никому его не сообщайте."))
    msg.status, msg.external_id, msg.error = ("sent", res.external_id, None) if res.ok else ("failed", None, res.error)
    return msg


# Owner, 17.12.2026: the sales department gets only CRM / lead / inbox notices and its own tasks; nothing else.
# Sign-in alerts (security) stay: they protect the account.
SALES_KINDS = frozenset({"lead", "lead_stale", "inbox", "task", "security"})


# Owner, 17.12.2026: the branch admin gets no notices about incoming messages and leads (the sales department works them).
ADMIN_SKIP = frozenset({"inbox", "lead", "lead_stale"})


# Owner, 17.12.2026: a targetologist gets only his own notices: his tasks, news, pay, complaints, training, security.
TARGET_KINDS = frozenset({"task", "security", "news", "payroll", "complaint", "training"})


async def _roles(db: AsyncSession, user_id: int) -> list[tuple[str, str]]:
    from app.models.identity import Role, UserRole

    rows = (await db.execute(select(Role.code, Role.name).join(UserRole, UserRole.role_id == Role.id)
                             .where(UserRole.user_id == user_id))).all()
    return [(c, (n or "").lower()) for c, n in rows]


def _allow(roles: list[tuple[str, str]]) -> frozenset[str] | None:
    """The only kinds a person gets, or None for all. Narrowed when every role is «Отдел продаж» or a targetologist."""
    if not roles:
        return None
    kinds: set[str] = set()
    for code, name in roles:
        if code == "sales":
            kinds |= SALES_KINDS
        elif "таргет" in name or code == "smm" or "smm" in name or "смм" in name:  # SMM too (owner, 22.12.2026)
            kinds |= TARGET_KINDS
        else:
            return None
    return frozenset(kinds)


async def only_kinds(db: AsyncSession, user_id: int) -> frozenset[str] | None:
    """The notice kinds this person gets, or None for all."""
    return _allow(await _roles(db, user_id))


async def wants(db: AsyncSession, user_id: int, kind: str) -> bool:
    roles = await _roles(db, user_id)
    only = _allow(roles)
    codes = {c for c, _ in roles}
    if only is not None:
        return kind in only
    if kind in ADMIN_SKIP and "branch_admin" in codes and "sales" not in codes:
        return False
    return True


async def kind_filter(db: AsyncSession, user_id: int):
    """SQL condition on Notification.kind: older notices of kinds the person no longer gets are not shown or counted."""
    roles = await _roles(db, user_id)
    only = _allow(roles)
    codes = {c for c, _ in roles}
    if only is not None:
        return Notification.kind.in_(only)
    if "branch_admin" in codes and "sales" not in codes:
        return Notification.kind.not_in(ADMIN_SKIP)
    return Notification.id.is_not(None)


async def notify_user(db: AsyncSession, user_id: int, kind: str, title: str, body: str | None = None,
                      link: str | None = None, meta_: dict | None = None) -> bool:
    if not await wants(db, user_id, kind):
        return False
    # The columns hold 255 characters: a longer text is cut here, it must never fail the action that caused the notice.
    cut = lambda v: v if v is None or len(v) <= 255 else v[:254] + "…"  # noqa: E731
    db.add(Notification(user_id=user_id, at=datetime.now(UTC), kind=kind, title=cut(title), body=cut(body),
                        link=link if link is None or len(link) <= 255 else None, meta=meta_ or {}))
    return True


async def get_template(db: AsyncSession, code: str, locale: str) -> MessageTemplate | None:
    tpl = await db.scalar(select(MessageTemplate).where(MessageTemplate.code == code, MessageTemplate.locale == locale))
    if tpl is None and locale != "ru":
        tpl = await db.scalar(select(MessageTemplate).where(MessageTemplate.code == code, MessageTemplate.locale == "ru"))
    return tpl


async def notify_guardians(db: AsyncSession, student: Student, code: str, variables: dict,
                           ref: tuple[str, int] | None = None) -> int:
    """Send template `code` to every guardian of the student (adult student without guardians: to the student).

    Owner, 15.12.2026: the school never writes first in WhatsApp (the number is linked by QR and could be banned), so
    the text goes to the person's chat «One English — уведомления» and to the notifications with a push. People with no
    account in the app get nothing. Returns the count of people reached."""
    from app.services.chats import school_notice

    rows = (
        await db.execute(
            select(StudentGuardian, User).join(User, User.id == StudentGuardian.user_id)
            .where(StudentGuardian.student_id == student.id, StudentGuardian.notify.is_(True))
        )
    ).all()
    targets: list[tuple[str, int | None]] = [(u.locale, u.id) for g, u in rows]
    if not targets and student.user_id:
        targets = [("ru", student.user_id)]
    sent = 0
    for locale, uid in targets:
        if not uid:
            continue
        tpl = await get_template(db, code, locale)
        if tpl is None or not tpl.enabled:
            continue
        text = render(tpl.body, {"name": student.full_name.split(" ")[0], **variables})
        # a parent may have several children: the chat says whose it is
        await school_notice(db, uid, text if "{name}" in tpl.body else f"{student.full_name}\n{text}", student.branch_id)
        await notify_user(db, uid, code, text[:120], link=f"/portal/children/{student.id}")
        sent += 1
    return sent


async def retry_failed(db: AsyncSession) -> int:
    """WhatsApp is never retried: the school does not write first there (owner, 15.12.2026); old failed ones stay failed."""
    rows = await db.scalars(
        select(OutboundMessage).where(OutboundMessage.status == "failed", OutboundMessage.attempts < MAX_ATTEMPTS,
                                      OutboundMessage.channel != "whatsapp")
    )
    n = 0
    for msg in rows:
        if msg.body == "[скрыто]":
            continue
        await _deliver(msg, msg.body)
        n += 1
    return n
