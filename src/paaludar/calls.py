"""Glue between ivr.dialog and the database. A telephony adapter only needs to
play Turn.say, collect digits or speech, and post them to call_input."""

import copy
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import production, services
from .ivr import dialog
from .ivr.scripts import MONTHS, product_name
from .models import Assignment, AssignmentStatus, Call, Member, Order, Transfer, TransferStatus

MIN_MAX_PER_DAY = 50  # a spoken count above max(3 x her rate, this) is treated as mis-heard


def _context(s: Session, flow: str, member: Member, order: Order, day: date, ref_id: int | None) -> dict:
    lang = member.language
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
        if t is None or t.to_member != member.id or t.status != TransferStatus.PROPOSED:
            raise services.WorkflowError("no open offer for this member")
        ctx |= {"giver": s.get(Member, t.from_member).name, "n": t.pieces}
    else:
        raise services.WorkflowError(f"unknown flow {flow}")
    return ctx


def start_call(s: Session, flow: str, member_id: str, order_id: int, day: date, ref_id: int | None = None) -> tuple[Call, dialog.Turn]:
    member, order = s.get(Member, member_id), s.get(Order, order_id)
    if member is None or order is None:
        raise services.WorkflowError("unknown member or order")
    state = dialog.new_call(flow, member.language, _context(s, flow, member, order, day, ref_id))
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
        services.respond(s, s.get(Assignment, call.ref_id), data["accept"])
    elif kind == "transfer":
        production.respond_transfer(s, s.get(Transfer, call.ref_id), data["accept"])
    else:
        raise ValueError(f"unknown effect {kind}")


def start_checkin_calls(s: Session, order: Order, day: date) -> list[tuple[Call, dialog.Turn]]:
    """The 7 pm round: one call per member with accepted pieces."""
    members = s.scalars(
        select(Assignment.member_id).where(Assignment.order_id == order.id, Assignment.accepted > 0).order_by(Assignment.member_id)
    ).all()
    return [start_call(s, "checkin", m, order.id, day) for m in members]
