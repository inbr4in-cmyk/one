from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import forbidden
from app.core.permissions import BRANCH, NETWORK, OWN, PORTAL_MODULES, Grants
from app.core.ratelimit import client_ip
from app.core.security import decode_access_token
from app.models.identity import AuthSession, User, UserKind

DB = Annotated[AsyncSession, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


@dataclass
class Actor:
    user: User
    session_id: int
    mfa: bool
    ip: str
    grants: Grants = field(default_factory=Grants)
    branch_ids: set[int] = field(default_factory=set)
    role_codes: set[str] = field(default_factory=set)
    # every role the person holds (code → name); role_codes is narrowed to the one picked in «Работать как»
    all_roles: dict[str, str] = field(default_factory=dict)
    # Funnel stages the admin closed for this person (table «сотрудник × этап»): hidden, or view only.
    stage_hidden: set[int] = field(default_factory=set)
    stage_readonly: set[int] = field(default_factory=set)
    stage_own: set[int] = field(default_factory=set)  # on these stages only the leads I own or am responsible for
    # «Найм»: a trainee also learns the courses and regulations of his future role (no rights of it)
    learn_codes: set[str] = field(default_factory=set)

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def is_owner(self) -> bool:
        return "owner" in self.role_codes

    @property
    def is_staff(self) -> bool:
        return self.user.kind == UserKind.STAFF

    def can(self, module: str, action: str) -> bool:
        return self.grants.scope(module, action) is not None

    def scope(self, module: str, action: str) -> str:
        s = self.grants.scope(module, action)
        if s is None:
            raise forbidden()
        return s

    def branches_for(self, module: str, action: str) -> set[int] | None:
        """None means every branch (network scope)."""
        s = self.scope(module, action)
        return None if s == NETWORK else set(self.branch_ids)

    def ensure_branch(self, module: str, action: str, branch_id: int | None) -> None:
        allowed = self.branches_for(module, action)
        if allowed is not None and branch_id not in allowed:
            raise forbidden("Нет доступа к этому филиалу")

    def is_own_scope(self, module: str, action: str) -> bool:
        return self.scope(module, action) == OWN


async def load_actor(db: AsyncSession, user: User, session_id: int, mfa: bool, ip: str) -> Actor:
    actor = Actor(user=user, session_id=session_id, mfa=mfa, ip=ip)
    actor.branch_ids = {b.branch_id for b in user.branches}
    live = [ur.role for ur in user.roles if ur.role.archived_at is None]
    actor.all_roles = {r.code: r.name for r in live}
    only = user.active_role if user.active_role in actor.all_roles and len(live) > 1 else None
    for role in live:
        if only and role.code != only:
            continue  # «Работать как»: the other roles' accesses are switched off until the person switches back
        actor.role_codes.add(role.code)
        for p in role.permissions:
            actor.grants.add(p.module, p.action, p.scope)
    actor.learn_codes = set(actor.role_codes) | ({user.intern_role} if user.intern_role and "intern" in actor.role_codes else set())
    if actor.is_staff and actor.can("crm", "view") and not actor.can("roles", "manage"):
        from app.models.crm import LeadStageAccess

        for stage_id, level in await db.execute(select(LeadStageAccess.stage_id, LeadStageAccess.level)
                                                .where(LeadStageAccess.user_id == user.id)):
            {"none": actor.stage_hidden, "own": actor.stage_own}.get(level, actor.stage_readonly).add(stage_id)
    return actor


async def current_actor(
    request: Request,
    db: DB,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Actor:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется вход", headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        data = decode_access_token(creds.credentials)
    except jwt.PyJWTError:
        raise unauthorized from None
    # The session must still be alive: logout / "end session" take effect immediately.
    sess = await db.get(AuthSession, int(data["sid"]))
    now = datetime.now(UTC)
    if sess is None or not sess.is_live(now) or sess.user_id != int(data["sub"]):
        raise unauthorized
    user = await db.scalar(select(User).where(User.id == sess.user_id))
    if user is None or not user.is_active or user.archived_at is not None:
        raise unauthorized
    actor = await load_actor(db, user, sess.id, bool(data.get("mfa")), client_ip(request))
    request.state.actor = actor
    return actor


CurrentActor = Annotated[Actor, Depends(current_actor)]


def ensure_staff_mfa(actor: "Actor") -> None:
    """For endpoints open to both staff and portal users: staff still need their 2FA session."""
    if actor.is_staff and get_settings().require_staff_2fa and not actor.mfa:
        raise forbidden("Включите двухфакторную защиту, чтобы работать в системе")


def require(module: str, action: str):
    """Route dependency: the actor must hold module.action (any scope)."""

    async def dep(actor: CurrentActor) -> Actor:
        if not actor.can(module, action):
            raise forbidden()
        # Portal accounts never reach staff modules, whatever a role says.
        if not actor.is_staff and module not in PORTAL_MODULES:
            raise forbidden()
        # Every staff action needs a 2FA session: money, contacts and exports are spread across many modules.
        if actor.is_staff and get_settings().require_staff_2fa and not actor.mfa:
            raise forbidden("Включите двухфакторную защиту, чтобы работать в системе")
        return actor

    return Depends(dep)


def require_staff():
    async def dep(actor: CurrentActor) -> Actor:
        if not actor.is_staff:
            raise forbidden()
        if get_settings().require_staff_2fa and not actor.mfa:
            raise forbidden("Включите двухфакторную защиту, чтобы работать в системе")
        return actor

    return Depends(dep)


__all__ = ["DB", "Actor", "CurrentActor", "require", "require_staff", "OWN", "BRANCH", "NETWORK"]
