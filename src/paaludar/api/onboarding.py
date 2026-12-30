"""SHGs and their members: who is in Paaludar, what they make, and adding them."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import disbursements, leaving, onboarding, payouts, services, trades
from ..core import password, schedule
from ..db import get_session
from ..models import Group, Member, Role, User
from . import access
from .access import Me, act, federation_in_scope

router = APIRouter()
DB = Annotated[Session, Depends(get_session)]


def _commit(s: Session, fn, *args, **kw):
    try:
        out = fn(s, *args, **kw)
        s.commit()
        return out
    except services.WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))


@router.get("/trades")
def list_trades():
    return [{"id": k, "label": v} for k, v in trades.TRADES.items()]


@router.get("/trades/guess")
def guess_trade(product: str = ""):
    """The trade a product's words point to, or null; the office bearer confirms it."""
    return {"trade": trades.guess(product)}


def _masked_phone(phone: str) -> str:
    return "ending " + phone[-4:]


def _member_out(g: Group, m: Member) -> dict:
    d = disbursements.destination(m)
    return {"id": m.id, "name": m.name, "phone": _masked_phone(m.phone), "language": m.language,
            "trades": m.trades, "status": m.status, "is_leader": m.id == g.leader_id,
            "declared_rate": m.declared_rate, "measured_rate": m.measured_rate, "rate": services.member_rate(m),
            "pin_set": m.pin_hash is not None, "pin_locked": payouts.pin_locked(m),
            "paid_to": d.masked if d else None, "proposed": p.masked if (p := disbursements.pending(m)) else None,
            # who may have it confirmed on her own phone: not the one who entered it
            "proposed_by_leader": p is not None and m.pending_by == g.leader_id != m.id}


@router.get("/groups/{group_id}/members")
def group_members(group_id: str, s: DB):
    g = s.get(Group, group_id)
    if g is None:
        raise HTTPException(404, "group not found")
    if leaving.sweep(s, g):
        s.commit()
    return {"group": {"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id,
                      "trades": onboarding.group_trades(g), "delivered_orders": g.delivered_orders,
                      "checks_per_day": g.checks_per_day, "paid_to": (d.masked if (d := disbursements.destination(g)) else None)},
            "members": [_member_out(g, m) for m in g.members if m.status != "left"]}


class MemberIn(BaseModel):
    id: str = Field(description="her LokOS member ID")
    name: str
    phone: str
    language: Literal["kn", "hi"]
    trades: list[str] = Field(min_length=1, description="what she can make; the first is her main trade")
    declared_rate: int = Field(description="pieces a day she says she makes in her main trade")
    consent: bool = Field(False, description="she heard the consent notice in her language and agreed")
    upi_id: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None
    actor: str | None = None


def _new(body: MemberIn) -> onboarding.NewMember:
    return onboarding.NewMember(**body.model_dump(exclude={"actor"}))


@router.post("/groups/{group_id}/members")
def add_member(group_id: str, body: MemberIn, p: Me, s: DB):
    g = s.get(Group, group_id)
    if g is None:
        raise HTTPException(404, "group not found")
    m = _commit(s, onboarding.add_member, g, _new(body), act(p, body.actor))
    return _member_out(g, m)


class GroupIn(BaseModel):
    federation_id: str
    id: str = Field(description="the SHG's LokOS ID")
    name: str
    village: str
    checks_per_day: int | None = Field(None, description="pieces the leader can check and pack a day")
    bank_account: str | None = None
    ifsc: str | None = None
    leader: MemberIn
    leader_password: str = Field(max_length=256, description="temporary; she chooses her own at first sign-in")
    actor: str | None = None


@router.post("/groups")
def add_group(body: GroupIn, p: Me, s: DB):
    """The SHG, its leader as its first member, and her dashboard account, in one step."""
    federation_in_scope(p, body.federation_id)
    if why := password.problem(body.leader_password):
        raise HTTPException(400, why)
    try:
        phone = onboarding.phone_key(body.leader.phone)
    except services.WorkflowError as e:
        raise HTTPException(400, str(e))
    if s.scalars(select(User).where(User.phone == phone)).first():
        raise HTTPException(409, "a dashboard account with the leader's phone number exists")
    actor = act(p, body.actor)
    try:  # one transaction: no group is left without its leader's account
        g = onboarding.add_group(s, body.federation_id, body.id, body.name, body.village, _new(body.leader), actor,
                                 checks_per_day=body.checks_per_day, bank_account=body.bank_account or None,
                                 ifsc=body.ifsc)
        leader = s.get(Member, g.leader_id)
        u = User(phone=leader.phone, name=f"{leader.name} (leader, {g.name})", role=Role.LEADER, member_id=leader.id,
                 password_hash=password.hash_password(body.leader_password), must_change_password=True,
                 created_by=actor)
        s.add(u)
        s.flush()
        services.record(s, "user.created", actor, {"user": u.id, "role": u.role, "federation": None,
                                                    "member": leader.id})
        s.commit()
    except services.WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    return {"group": g.id, "leader": leader.id, "user": u.id, "members": [_member_out(g, m) for m in g.members]}


def _member(s: Session, member_id: str) -> Member:
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    return m


class DetailsIn(BaseModel):
    name: str
    phone: str = Field("", description="left empty: her number stays")
    language: Literal["kn", "hi"]
    actor: str | None = None


@router.post("/members/{member_id}/details")
def correct_member(member_id: str, body: DetailsIn, p: Me, s: DB):
    m = _member(s, member_id)
    _commit(s, leaving.correct, m, act(p, body.actor), body.name, body.phone, body.language)
    return _member_out(m.group, m)


class LeaveIn(BaseModel):
    actor: str | None = None


@router.post("/members/{member_id}/leave")
def member_leaves(member_id: str, body: LeaveIn, p: Me, s: DB):
    """She asked to stop. No more work or calls; her details go now, or once she has been paid."""
    waits = _commit(s, leaving.leave, _member(s, member_id), act(p, body.actor), schedule.today(datetime.now(schedule.IST)))
    return {"removed": not waits, "waits_for_orders": waits}


class LeaderIn(BaseModel):
    member_id: str
    password: str = Field(max_length=256, description="temporary; she chooses her own at first sign-in")
    actor: str | None = None


def _new_leader(s: Session, g: Group, m: Member | None, actor: str, pw: str) -> User:
    """The group, the old leader's sign-in and the new one's change together or not at all."""
    was = leaving.change_leader(s, g, m, actor)
    if (old := s.scalars(select(User).where(User.member_id == was)).first()) and old.active:
        old.active = False
        access.end_sessions(s, old.id)
        services.record(s, "user.deactivated", actor, {"user": old.id})
    u = s.scalars(select(User).where(User.member_id == m.id)).first()  # she may have led it before
    taken = s.scalars(select(User).where(User.phone == m.phone)).first()
    if taken is not None and taken is not u:
        raise services.WorkflowError("another dashboard account has her phone number")
    kind = "user.activated" if u else "user.created"
    if u is None:
        u = User(member_id=m.id, role=Role.LEADER, created_by=actor)
        s.add(u)
    u.phone, u.name = m.phone, f"{m.name} (leader, {g.name})"
    u.password_hash, u.must_change_password, u.active = password.hash_password(pw), True, True
    u.failed_logins, u.locked_until = 0, None
    s.flush()
    services.record(s, kind, actor, {"user": u.id, "role": u.role, "federation": None, "member": m.id})
    return u


@router.post("/groups/{group_id}/leader")
def change_leader(group_id: str, body: LeaderIn, p: Me, s: DB):
    g = s.get(Group, group_id)
    if g is None:
        raise HTTPException(404, "group not found")
    if why := password.problem(body.password):
        raise HTTPException(400, why)
    u = _commit(s, _new_leader, g, s.get(Member, body.member_id), act(p, body.actor), body.password)
    return {"group": g.id, "leader": g.leader_id, "user": u.id}
