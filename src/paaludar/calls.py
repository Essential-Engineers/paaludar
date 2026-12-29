"""Glue between ivr.dialog and the database. A telephony adapter only needs to
play Turn.say, collect digits or speech, and post them to call_input."""

import copy
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import alerts, disbursements, payouts, production, services
from .core import pin
from .core.payout import Vote
from .ivr import dialog
from .ivr.scripts import FEDERATION, MONTHS, product_name
from .models import (Assignment, AssignmentStatus, Call, Member, Order, PayoutLine, PayoutStatus, Transfer,
                     TransferStatus)

MIN_MAX_PER_DAY = 50  # a spoken count above max(3 x her rate, this) is treated as mis-heard


def _context(s: Session, flow: str, member: Member, order: Order, day: date, ref_id: int | None, lang: str) -> dict:
    ctx = {"name": member.name, "product": product_name(order.product, lang)}
    if flow == "checkin":
        a = production._assignment(s, order.id, member.id)
        ctx |= {"committed": a.accepted, "made_before": production._made(s, order.id, member.id, before=day),
                "max_per_day": max(3 * services.member_rate(member), MIN_MAX_PER_DAY)}
    elif flow == "accept":
        a = s.get(Assignment, ref_id)
        if a is None or a.member_id != member.id or a.status != AssignmentStatus.PROPOSED:
            raise services.WorkflowError("no open assignment for this member")
        ctx |= {"n": a.proposed, "day": order.due.day, "month": MONTHS.get(lang, MONTHS["en"])[order.due.month - 1]}
    elif flow == "offer":
        t = s.get(Transfer, ref_id)
        if t is None or t.order_id != order.id or t.to_member != member.id or t.status != TransferStatus.PROPOSED:
            raise services.WorkflowError("no open offer for this member")
        ctx |= {"giver": s.get(Member, t.from_member).name if t.from_member else None, "n": t.pieces}
    elif flow == "statement":
        line = s.get(PayoutLine, ref_id)
        if line is None or line.member_id != member.id or line.payout.order_id != order.id:
            raise services.WorkflowError("no statement for this member")
        if line.payout.status != PayoutStatus.VOTING:
            raise services.WorkflowError(f"payout is {line.payout.status}; voting is not open")
        if not member.pin_hash:
            raise services.WorkflowError("member has no PIN")
        if payouts.pin_locked(member):
            raise services.WorkflowError("PIN is locked; her leader must reset it")
        ctx |= {"made": line.made, "paid": line.accepted, "share": line.share}
    elif flow == "account":
        d = disbursements.pending(member)
        if d is None:
            raise services.WorkflowError("no account change is waiting for her")
        if not member.pin_hash:
            raise services.WorkflowError("member has no PIN")
        if payouts.pin_locked(member):
            raise services.WorkflowError("PIN is locked; her leader must reset it")
        by = s.get(Member, member.pending_by)
        ctx |= {"by": by.name if by else FEDERATION.get(lang, FEDERATION["en"]), "method": d.method} | _spoken(d)
    elif flow == "leader":
        group = alerts.leader_of(s, member.id)
        if group is None:
            raise services.WorkflowError("she is not a group leader")
        about = day - timedelta(days=1)  # the morning call is about the evening before
        items = alerts.pending(s, order, group.id, about)
        if not items:
            raise services.WorkflowError("nothing new to tell her")
        ctx |= {"group": group.id, "about": about.isoformat(), "items": alerts.spoken(items)}
    else:
        raise services.WorkflowError(f"unknown flow {flow}")
    return ctx


def _spoken(d) -> dict:
    """Enough of the proposed account for her to recognise it, never all of it: the call state is stored."""
    if d.method == "bank":
        return {"tail": " ".join(d.account[-4:])}
    name, _, handle = d.upi_id.partition("@")
    return {"start": " ".join(name[:2]), "handle": handle}


def start_call(s: Session, flow: str, member_id: str, order_id: int, day: date, ref_id: int | None = None,
               lang: str | None = None) -> tuple[Call, dialog.Turn]:
    """lang overrides her language for this one call: the dashboard plays calls in English for visitors."""
    member, order = s.get(Member, member_id), s.get(Order, order_id)
    if member is None or order is None:
        raise services.WorkflowError("unknown member or order")
    if member.status in ("leaving", "left"):
        raise services.WorkflowError("she asked for no more calls")
    lang = lang or member.language
    state = dialog.new_call(flow, lang, _context(s, flow, member, order, day, ref_id, lang))
    turn = dialog.step(state)
    state["say"] = turn.say  # what the phone bridge plays first
    call = Call(member_id=member_id, order_id=order_id, flow=flow, ref_id=ref_id, day=day, state=state)
    s.add(call)
    s.flush()
    return call, turn


def call_input(s: Session, call: Call, digits: str | None = None, speech: str | None = None) -> dialog.Turn:
    if call.done:
        raise services.WorkflowError("call has ended")
    state = copy.deepcopy(call.state)  # reassign so SQLAlchemy sees the JSON change
    if dialog.is_secret(state) and digits is not None:
        # The PIN is checked here; the dialog and the stored call state only ever see right or wrong.
        member = s.get(Member, call.member_id)
        right = not payouts.pin_locked(member) and pin.check(digits.rstrip("#"), member.pin_hash)
        if not right and member.pin_failures + 1 >= payouts.PIN_LOCK_AFTER:
            state["data"]["pin_fails"] = dialog.MAX_PIN_TRIES - 1  # this miss locks her PIN: end the call
        digits = dialog.PIN_OK if right else dialog.PIN_BAD
    turn = dialog.step(state, digits, speech)
    if turn.effect:
        _apply(s, call, *turn.effect)
    state["say"] = turn.say
    call.state, call.done = state, turn.done
    return turn


def _apply(s: Session, call: Call, kind: str, data: dict) -> None:
    order = s.get(Order, call.order_id)
    if kind == "checkin.count":
        production.record_checkin(s, order, call.member_id, call.day, data["made"], channel="ivr")
    elif kind == "checkin.absent":
        start = call.day + timedelta(days=1)
        production.record_absence(s, order, call.member_id, start, data["days"], data["reason"])
    elif kind == "accept":
        services.respond(s, s.get(Assignment, call.ref_id), data["accept"], call.day)
    elif kind == "transfer":
        production.respond_transfer(s, s.get(Transfer, call.ref_id), data["accept"], call.day)
    elif kind == "pin.failed":
        payouts.pin_failed(s, s.get(Member, call.member_id))
    elif kind == "statement.heard":
        payouts.mark_heard(s, s.get(PayoutLine, call.ref_id), via=f"call:{call.id}")
    elif kind == "account":
        disbursements.confirm_account(s, s.get(Member, call.member_id), data["accept"], via=f"call:{call.id}")
    elif kind == "leader.told":
        c = call.state["ctx"]
        alerts.told(s, order, c["group"], date.fromisoformat(c["about"]), c["items"], via=f"call:{call.id}")
    elif kind == "vote":
        payouts.record_vote(s, s.get(PayoutLine, call.ref_id), Vote(data["vote"]), via=f"call:{call.id}")
    else:
        raise ValueError(f"unknown effect {kind}")


def start_checkin_calls(s: Session, order: Order, day: date) -> list[tuple[Call, dialog.Turn]]:
    """The 7 pm round: one call per member with accepted pieces."""
    members = s.scalars(
        select(Assignment.member_id).where(Assignment.order_id == order.id, Assignment.accepted > 0).order_by(Assignment.member_id)
    ).all()
    return [start_call(s, "checkin", m, order.id, day) for m in members]
