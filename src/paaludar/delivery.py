"""Week 3, first step: handover to the leader, the buyer's receipt, and closing a group's delivery.

Closing locks the numbers that payouts are computed from and feeds what happened back into each
member's rate and reliability and the group's pass rate, so the next order is split on measured
numbers.
"""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import family, inspection, moves
from .core import delivery as core
from .core.capacity import update_rate
from .models import Absence, Assignment, CheckIn, Delivery, Group, GroupShare, Handover, Member, Order, OrderStatus
from .production import _made, last_work_day
from .services import WorkflowError, lock_order, member_rate, record, unanswered


def _members(s: Session, order: Order, group_id: str) -> list[tuple[Assignment, Member]]:
    """Members of the group who still had pieces at the end (after moves)."""
    return s.execute(
        select(Assignment, Member).join(Member)
        .where(Assignment.order_id == order.id, Member.group_id == group_id, Assignment.accepted > 0)
        .order_by(Member.id)
    ).all()


def _delivery(s: Session, order: Order, group_id: str) -> Delivery | None:
    return s.scalars(select(Delivery).where(Delivery.order_id == order.id, Delivery.group_id == group_id)).first()


def _handovers(s: Session, order: Order, group_id: str) -> dict[str, Handover]:
    rows = s.scalars(select(Handover).join(Member).where(Handover.order_id == order.id, Member.group_id == group_id))
    return {h.member_id: h for h in rows}


def _set_paid(handovers: dict[str, Handover], sent: int, accepted: int, tagged: dict[str, int]) -> dict[str, int]:
    try:
        paid = core.paid_pieces([core.Handover(h.member_id, h.handed_in, h.passed) for h in handovers.values()],
                                sent, accepted, tagged)
    except ValueError as e:
        raise WorkflowError(str(e)) from e
    for m_id, n in paid.items():
        handovers[m_id].paid = n
    return paid


def record_handover(s: Session, order: Order, member_id: str, handed_in: int, passed: int, leader: str,
                    material_faults: int = 0) -> Handover:
    """The leader counts and checks one member's pieces. A re-count replaces the row (the log keeps
    both) and, if the buyer's receipt is already in, re-works the paid pieces. Locked once closed."""
    lock_order(s, order)
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    member = s.get(Member, member_id)
    if member is None:
        raise WorkflowError("unknown member")
    if member.group.leader_id != leader:
        raise WorkflowError("only the member's group leader can record her handover")
    if not any(m.id == member_id for _, m in _members(s, order, member.group_id)):
        raise WorkflowError("member has no accepted pieces in this order")
    if not 0 <= passed <= handed_in:
        raise WorkflowError("passed must be between 0 and handed in")
    if not 0 <= material_faults <= handed_in - passed:
        raise WorkflowError("pieces spoiled by faulty material must be among the ones that did not pass")
    a = moves.assignment(s, order, member_id)
    if handed_in > a.accepted:
        raise WorkflowError(f"she agreed to {a.accepted} pieces, so she can't hand in {handed_in}")
    d = _delivery(s, order, member.group_id)
    if d is not None and d.closed_by:
        raise WorkflowError("group's delivery is closed")
    h = s.scalars(select(Handover).where(Handover.order_id == order.id, Handover.member_id == member_id)).first()
    if h is None and (why := inspection.keeps_back(s, order, member_id, handed_in)):
        raise WorkflowError(why)
    for t in moves.open_moves(s, order.id, member_id) + moves.open_moves(s, order.id, giver=member_id):
        moves.lapse(s, t, "handed in", leader)
    moves.settle_extra(a)
    previous = None if h is None else {"handed_in": h.handed_in, "passed": h.passed}
    if h is None:
        h = Handover(order_id=order.id, member_id=member_id, handed_in=handed_in, passed=passed, material_faults=material_faults, recorded_by=leader)
        s.add(h)
    else:
        h.handed_in, h.passed, h.material_faults, h.recorded_by = handed_in, passed, material_faults, leader
    paid = None
    if d is not None:
        s.flush()
        paid = _set_paid(_handovers(s, order, member.group_id), d.sent, d.accepted, d.tagged)
    record(s, "delivery.handover", leader, {
        "order": order.id, "member": member_id, "handed_in": handed_in, "passed": passed,
        "checked_in": _made(s, order.id, member_id), "replaces": previous, "paid": paid,
    } | ({"material_faults": material_faults} if material_faults else {}))
    s.flush()
    return h


def record_delivery(s: Session, order: Order, group_id: str, day: date, sent: int, accepted: int,
                    tagged: dict[str, int], buyer_ref: str | None, actor: str) -> Delivery:
    """The buyer's receipt for one group. Works out the pieces each member is paid for.
    Can be re-recorded until the group is closed."""
    lock_order(s, order)
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    members = _members(s, order, group_id)
    if not members:
        raise WorkflowError("group has no pieces in this order")
    if n := sum(1 for a in s.scalars(select(Assignment).join(Member).where(
            Assignment.order_id == order.id, Member.group_id == group_id)) if unanswered(a)):
        raise WorkflowError(f"{n} of the group's members have not answered about their number yet")
    handovers = _handovers(s, order, group_id)
    missing = [m.id for _, m in members if m.id not in handovers]
    if missing:
        raise WorkflowError(f"handover not recorded for {', '.join(missing)}")
    d = _delivery(s, order, group_id)
    if d is not None and d.closed_by:
        raise WorkflowError("group's delivery is closed")
    if d is None and (state := inspection.dispatch(s, order, group_id)) != "ok":
        raise WorkflowError("check some of the group's pieces before they are sent" if state == "check"
                            else "the leader is still going through the pieces you sent back")
    other = sum(x.accepted for x in s.scalars(select(Delivery).where(Delivery.order_id == order.id,
                                                                       Delivery.group_id != group_id)))
    if other + accepted > order.quantity:
        raise WorkflowError(f"buyer would accept {other + accepted}, more than the order's {order.quantity}")
    paid = _set_paid(handovers, sent, accepted, tagged)
    if d is None:
        d = Delivery(order_id=order.id, group_id=group_id, day=day, sent=sent, accepted=accepted,
                     tagged=tagged, buyer_ref=buyer_ref, recorded_by=actor)
        s.add(d)
    else:
        d.day, d.sent, d.accepted, d.tagged, d.buyer_ref, d.recorded_by = day, sent, accepted, tagged, buyer_ref, actor
    record(s, "delivery.received", actor, {
        "order": order.id, "group": group_id, "day": day.isoformat(), "sent": sent, "accepted": accepted,
        "tagged": tagged, "buyer_ref": buyer_ref, "paid": paid,
    })
    s.flush()
    return d


def _absent_days(absences: list[Absence], start: date, end: date) -> int:
    days = {a.start + timedelta(days=i) for a in absences for i in range(a.days)}
    return sum(1 for d in days if start <= d <= end)


def _record(s: Session, order: Order, a: Assignment, m: Member, h: Handover) -> core.MemberRecord:
    start, end = order.started_on, last_work_day(order)
    committed = a.accepted
    if order.cancelled_at is not None:  # she was stopped: what she didn't make is not held against her
        committed, end = min(committed, h.handed_in), max(start, min(end, order.cancelled_at.date()))
    worked = s.scalars(select(CheckIn.day).where(CheckIn.order_id == order.id, CheckIn.member_id == m.id,
                                                 CheckIn.made > 0)).all()
    last = min(max(worked), end) if worked else end  # she may have finished early
    absences = s.scalars(select(Absence).where(Absence.order_id == order.id, Absence.member_id == m.id)).all()
    span = (last - start).days + 1
    return core.MemberRecord(
        member_id=m.id, committed=committed, handed_in=h.handed_in,
        work_days=max(span - _absent_days(absences, start, last), 0),
        absent_days=_absent_days(absences, start, end), rate=member_rate(m),
        measured=m.measured_rate is not None, reliability_bp=m.reliability_bp,
    )


def close_delivery(s: Session, order: Order, group_id: str, actor: str) -> list[core.MemberUpdate]:
    """Lock the group's numbers and learn from them. Closing the last group also reconciles the order."""
    lock_order(s, order)
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    d = _delivery(s, order, group_id)
    if d is None:
        raise WorkflowError("record the buyer's receipt first")
    if d.closed_by:
        raise WorkflowError("group's delivery is already closed")
    handovers = _handovers(s, order, group_id)
    updates = []
    for a, m in _members(s, order, group_id):
        if order.cancelled_at is not None and not handovers[m.id].handed_in:
            continue
        u = core.update_member(_record(s, order, a, m, handovers[m.id]))
        m.measured_rate, m.reliability_bp = u.rate, u.reliability_bp
        updates.append(u)
    group = s.get(Group, group_id)
    before = group.pass_rate_bp
    observed = core.group_pass_bp(sum(h.handed_in for h in handovers.values()),
                                  sum(h.passed for h in handovers.values()), d.sent, d.accepted,
                                  sum(h.material_faults for h in handovers.values()))
    if observed is not None:
        group.pass_rate_bp = update_rate(group.pass_rate_bp, observed)
    group.delivered_orders += 1
    d.closed_by = actor
    record(s, "delivery.closed", actor, {
        "order": order.id, "group": group_id,
        "pass_rate_bp": {"before": before, "observed": observed, "after": group.pass_rate_bp},
        "members": {u.member_id: {"observed_rate": u.observed_rate, "rate": u.rate, "excused": u.excused,
                                  "order_reliability_bp": u.order_reliability_bp, "reliability_bp": u.reliability_bp}
                    for u in updates},
    })
    s.flush()
    finish(s, order, actor)
    return updates


def finish(s: Session, order: Order, actor: str) -> None:
    """Every group that still has pieces has closed its delivery: reconcile the order."""
    groups = s.scalars(select(GroupShare.group_id).where(GroupShare.order_id == order.id, GroupShare.proposed > 0)).all()
    if order.cancelled_at is not None:
        groups = family.still_open(s, order)
    closed = s.scalars(select(Delivery.group_id).where(Delivery.order_id == order.id, Delivery.closed_by.is_not(None))).all()
    if set(groups) <= set(closed) and order.cancelled_at is not None:
        family._end(s, order, actor)
    elif set(groups) <= set(closed):
        accepted = sum(s.scalars(select(Delivery.accepted).where(Delivery.order_id == order.id)))
        outstanding = order.quantity - accepted
        order.status = OrderStatus.PARTIAL if outstanding else OrderStatus.DELIVERED
        order.reserve = min(order.reserve, outstanding)
        record(s, f"order.{order.status}", actor, {"order": order.id, "accepted": accepted,
                                                   "outstanding": outstanding, "reserve": order.reserve})
    s.flush()


def delivery_report(s: Session, order: Order, group_id: str) -> dict:
    d = _delivery(s, order, group_id)
    handovers = _handovers(s, order, group_id)
    rows = []
    for a, m in _members(s, order, group_id):
        h = handovers.get(m.id)
        rows.append({"member": m.id, "name": m.name, "committed": a.accepted, "checked_in": _made(s, order.id, m.id),
                     "handed_in": h and h.handed_in, "passed": h and h.passed, "paid": h and h.paid})
    receipt = None if d is None else {"day": d.day.isoformat(), "sent": d.sent, "accepted": d.accepted,
                                      "tagged": d.tagged, "buyer_ref": d.buyer_ref, "closed": d.closed_by is not None}
    return {"group": group_id, "members": rows, "receipt": receipt}
