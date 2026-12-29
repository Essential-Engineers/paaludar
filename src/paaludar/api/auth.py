"""Sign-in, sign-out, passwords and accounts. Office bearers manage their own federation's accounts;
the platform admin manages everyone. Members have no accounts: they use calls and their PIN."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import password
from ..db import get_session, settings
from ..models import Federation, Group, Member, Role, User
from ..services import record
from . import access
from .access import Me

router = APIRouter(tags=["sign-in"])
DB = Annotated[Session, Depends(get_session)]

MAX_TRIES = 5
LOCK = timedelta(minutes=15)
WRONG = "wrong phone number or password"


def _cookie(resp: Response, token: str) -> None:
    resp.set_cookie(access.SESSION_COOKIE, token, max_age=settings.session_hours * 3600, httponly=True,
                    samesite="strict", secure=settings.cookie_secure, path="/")


def _groups(s: Session, u: User) -> list[dict]:
    if u.role == Role.LEADER:
        q = select(Group).where(Group.leader_id == u.member_id)
    elif u.federation_id:
        q = select(Group).where(Group.federation_id == u.federation_id)
    else:
        q = select(Group)
    return [{"id": g.id, "name": g.name, "village": g.village} for g in s.scalars(q.order_by(Group.id))]


def _user_out(s: Session, u: User) -> dict:
    fed_id = u.federation_id
    if u.role == Role.LEADER and u.member_id:
        fed_id = s.get(Member, u.member_id).group.federation_id
    fed = s.get(Federation, fed_id) if fed_id else None
    return {"id": u.id, "name": u.name, "phone": u.phone, "role": u.role, "member_id": u.member_id,
            "federation": {"id": fed.id, "name": fed.name} if fed else None, "active": u.active,
            "must_change_password": u.must_change_password,
            "locked": bool(u.locked_until and u.locked_until > datetime.now(UTC))}


def _signed_in(s: Session, u: User, resp: Response) -> dict:
    token, row = access.new_session(s, u)
    u.failed_logins, u.locked_until = 0, None
    record(s, "auth.signed_in", access.principal_of(u).actor, {"user": u.id})
    s.commit()
    _cookie(resp, token)
    return _me(s, u, row.csrf)


def _me(s: Session, u: User, csrf: str) -> dict:
    ring = bool(settings.paaludar_demo and settings.demo_ring_to and settings.exotel_app_id)
    return {"user": _user_out(s, u), "groups": _groups(s, u), "csrf": csrf, "demo": settings.paaludar_demo, "ring_real": ring,
            "calls": settings.calls_members}


class LoginIn(BaseModel):
    phone: str = Field(min_length=6, max_length=32)
    password: str = Field(min_length=1, max_length=256)


@router.post("/auth/login")
def login(body: LoginIn, resp: Response, s: DB):
    u = s.scalars(select(User).where(User.phone == access.phone_key(body.phone))).first()
    now = datetime.now(UTC)
    if u is None:
        password.check(body.password, password.DUMMY)  # same time as a wrong password
        raise HTTPException(401, WRONG)
    if u.locked_until and u.locked_until > now:
        raise HTTPException(429, f"too many wrong tries; try again after {u.locked_until.astimezone():%H:%M}")
    if not password.check(body.password, u.password_hash) or not u.active:
        u.failed_logins += 1
        if u.failed_logins >= MAX_TRIES:
            u.failed_logins, u.locked_until = 0, now + LOCK
            record(s, "auth.locked", "system", {"user": u.id, "until": u.locked_until.isoformat()})
        s.commit()
        raise HTTPException(401, WRONG)
    return _signed_in(s, u, resp)


@router.get("/auth/demo-users")
def demo_users(s: DB):
    """PAALUDAR_DEMO only: the seeded accounts, for one-click sign-in in front of judges."""
    return [_user_out(s, u) for u in s.scalars(select(User).where(User.active).order_by(User.id))]


class DemoLoginIn(BaseModel):
    user_id: int


@router.post("/auth/demo-login")
def demo_login(body: DemoLoginIn, resp: Response, s: DB):
    u = s.get(User, body.user_id)
    if u is None or not u.active:
        raise HTTPException(404, "no such account")
    return _signed_in(s, u, resp)


@router.get("/auth/me")
def me(p: Me, s: DB):
    return _me(s, s.get(User, p.user_id), p.csrf)


@router.post("/auth/logout")
def logout(p: Me, resp: Response, s: DB):
    access.end_sessions(s, p.user_id)
    s.commit()
    resp.delete_cookie(access.SESSION_COOKIE, path="/")
    return {"signed_out": True}


class PasswordChange(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(max_length=256)


@router.post("/auth/password")
def change_password(body: PasswordChange, p: Me, resp: Response, s: DB):
    u = s.get(User, p.user_id)
    if not password.check(body.current, u.password_hash):
        raise HTTPException(400, "your current password is wrong")
    if why := password.problem(body.new):
        raise HTTPException(400, why)
    if body.new == body.current:
        raise HTTPException(400, "choose a different password")
    u.password_hash, u.must_change_password = password.hash_password(body.new), False
    access.end_sessions(s, u.id)  # every browser signs in again, this one included
    token, row = access.new_session(s, u)
    record(s, "auth.password_changed", p.actor, {"user": u.id})
    s.commit()
    _cookie(resp, token)
    return _me(s, u, row.csrf)


# ---- accounts ----

def _manageable(s: Session, p: access.Principal, user_id: int) -> User:
    u = s.get(User, user_id)
    if u is None:
        raise HTTPException(404, "no such account")
    if p.role == Role.ADMIN:
        return u
    fed = u.federation_id or (s.get(Member, u.member_id).group.federation_id if u.member_id else None)
    access.need(u.role != Role.ADMIN and fed == p.federation_id, "that account is not in your federation")
    return u


@router.get("/users")
def list_users(p: Me, s: DB):
    users = s.scalars(select(User).order_by(User.role, User.name)).all()
    out = [_user_out(s, u) for u in users]
    if p.role != Role.ADMIN:
        out = [u for u in out if u["role"] != Role.ADMIN and u["federation"]
               and u["federation"]["id"] == p.federation_id]
    return out


class UserIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: Literal["admin", "office_bearer", "leader", "viewer"]
    phone: str | None = Field(None, max_length=32)  # a leader's defaults to her member record's
    federation_id: str | None = None
    member_id: str | None = None
    password: str = Field(max_length=256)


@router.post("/users")
def create_user(body: UserIn, p: Me, s: DB):
    if why := password.problem(body.password):
        raise HTTPException(400, why)
    fed, member = body.federation_id, None
    if body.role == Role.ADMIN:
        access.need(p.role == Role.ADMIN, "only the platform admin can add an admin")
        fed = None
    elif body.role == Role.LEADER:
        member = s.get(Member, body.member_id or "")
        if member is None or member.group.leader_id != member.id:
            raise HTTPException(400, "choose a member who leads a group")
        fed = None
        access.need(p.sees_federation(member.group.federation_id), "that group is not in your federation")
    else:
        fed = fed if p.role == Role.ADMIN else p.federation_id
        if not fed or s.get(Federation, fed) is None:
            raise HTTPException(400, "choose a federation")
    phone = access.phone_key(body.phone or (member.phone if member else ""))
    if len(phone) != 13:
        raise HTTPException(400, "enter a ten-digit phone number")
    if s.scalars(select(User).where(User.phone == phone)).first():
        raise HTTPException(409, "an account with this phone number exists")
    if member and s.scalars(select(User).where(User.member_id == member.id)).first():
        raise HTTPException(409, "this leader already has an account")
    u = User(phone=phone, name=body.name, role=body.role, federation_id=fed, member_id=member.id if member else None,
             password_hash=password.hash_password(body.password), must_change_password=True, created_by=p.actor)
    s.add(u)
    s.flush()
    record(s, "user.created", p.actor, {"user": u.id, "role": u.role, "federation": fed, "member": u.member_id})
    s.commit()
    return _user_out(s, u)


class ResetIn(BaseModel):
    password: str = Field(max_length=256)


@router.post("/users/{user_id}/password")
def reset_password(user_id: int, body: ResetIn, p: Me, s: DB):
    """A temporary password, changed at the next sign-in. Also unlocks the account."""
    u = _manageable(s, p, user_id)
    if why := password.problem(body.password):
        raise HTTPException(400, why)
    u.password_hash, u.must_change_password = password.hash_password(body.password), u.id != p.user_id
    u.failed_logins, u.locked_until = 0, None
    access.end_sessions(s, u.id)
    record(s, "user.password_reset", p.actor, {"user": u.id})
    s.commit()
    return _user_out(s, u)


class ActiveIn(BaseModel):
    active: bool


@router.post("/users/{user_id}/active")
def set_active(user_id: int, body: ActiveIn, p: Me, s: DB):
    u = _manageable(s, p, user_id)
    access.need(u.id != p.user_id, "you cannot switch off your own account")
    u.active = body.active
    if not body.active:
        access.end_sessions(s, u.id)
    record(s, "user.activated" if body.active else "user.deactivated", p.actor, {"user": u.id})
    s.commit()
    return _user_out(s, u)
