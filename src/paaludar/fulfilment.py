"""Reconcile buyer receipts and offer reserve work without changing an existing commitment."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .core.allocation import capped_split, split_among_few
from .core.money import BP, ceil_div
from .models import (Assignment, AssignmentStatus, Delivery, Group, Handover, Member, Order, OrderStatus,
                     Transfer, TransferStatus)
from . import workload
from .services import WorkflowError, days_free, lock_order, member_owed, record, works_on


def totals(order: Order, deliveries: list[Delivery]) -> dict:
    """All counts are buyer pieces. A receipt replaces that group's open target."""
    received = {d.group_id for d in deliveries}
    sent = sum(d.sent for d in deliveries)
    accepted = sum(d.accepted for d in deliveries)
    outstanding = order.quantity - accepted
    assigned = sum(gs.proposed for gs in order.shares if gs.group_id not in received)
    uncovered = max(outstanding - assigned, 0)
    return {"sent": sent, "accepted": accepted, "rejected": sent - accepted, "outstanding": outstanding,
            "assigned": assigned, "uncovered": uncovered, "reserve": min(order.reserve, uncovered)}


def receipts(s: Session, order: Order) -> list[Delivery]:
    return list(s.scalars(select(Delivery).where(Delivery.order_id == order.id)))


def pending(s: Session, order_id: int) -> list[Transfer]:
    return list(s.scalars(select(Transfer).where(Transfer.order_id == order_id,
                          Transfer.from_member.is_(None), Transfer.status == TransferStatus.PROPOSED)))


def _room(s: Session, order: Order, day: date, report: list[dict], received: set[str],
          excluded: set[str], recipient: str | None = None) -> dict[str, dict[str, int]]:
    """Net pieces per member, capped by remaining work days, pass rate and leader checks."""
    days = days_free(order, day) - 1  # the report already includes today
    if days <= 0:
        return {}
    handed = set(s.scalars(select(Handover.member_id).where(Handover.order_id == order.id)))
    unanswered = set(s.scalars(select(Member.group_id).join(Assignment).where(
        Assignment.order_id == order.id, Assignment.status == AssignmentStatus.PROPOSED)))
    busy = workload.busy(s, order.federation_id, day, besides=order.id)
    room = {}
    for share in order.shares:
        gid = share.group_id
        if not share.proposed or gid in received or gid in unanswered:
            continue
        group = s.get(Group, gid)
        rows = [r for r in report if r["group"] == gid]
        committed = sum(r["committed"] for r in rows)
        if committed * group.pass_rate_bp < share.proposed * BP:
            continue  # cover the original share first
        caps = {}
        for r in rows:
            mid = r["member"]
            m = s.get(Member, mid)
            if recipient and mid != recipient:
                continue  # validate one existing offer against the checks still available
            if (mid in handed or mid in excluded or r["days_out"] or not works_on(m, order.trade)
                    or r["made"] <= r["expected"] or r["short"]):
                continue
            remaining = max(r["committed"] - r["made"], 0)
            spare = r["can_still_make"] * m.reliability_bp // BP - remaining - member_owed(m, days + 1, busy)
            net = spare * group.pass_rate_bp // BP
            if net > 0:
                caps[mid] = net
        if group.checks_per_day is not None:
            left = sum(max(r["committed"] - r["made"], 0) for r in rows if r["member"] not in handed)
            # A separately rounded offer may need one extra piece per recipient.
            checks = max(group.checks_per_day * days - left - max(len(caps) - 1, 0), 0)
            caps, _ = capped_split(checks * group.pass_rate_bp // BP, caps)
        if sum(caps.values()):
            room[gid] = caps
    return room


def plan(s: Session, order: Order, day: date, report: list[dict], deliveries: list[Delivery]) -> dict:
    """One batch per group at a time. Declining a reserve offer leaves all original work intact."""
    history = list(s.scalars(select(Transfer).where(Transfer.order_id == order.id)))
    waiting = [t for t in history if t.status == TransferStatus.PROPOSED]
    held = sum(t.reserve_pieces or 0 for t in waiting)
    out = {"day": day, "revision": max((t.id for t in history), default=0),
           "pending": held, "pending_ids": [t.id for t in waiting if t.reserve_pieces], "offers": []}
    available = totals(order, deliveries)["reserve"]
    available -= held
    if (available <= 0 or order.cancelled_at is not None or order.status != OrderStatus.IN_PRODUCTION
            or not order.started_on or day < order.started_on):
        return out
    excluded = {t.to_member for t in history if t.reserve_pieces and t.status == TransferStatus.DECLINED}
    excluded.update(t.to_member for t in waiting)
    excluded.update(t.from_member for t in history if t.from_member and t.status == TransferStatus.ACCEPTED)  # she has too much
    room = _room(s, order, day, report, {d.group_id for d in deliveries}, excluded)
    # Pending offers already consume checking capacity. Keep those groups out of new batches.
    for t in waiting:
        if t.reserve_pieces:
            room.pop(s.get(Member, t.to_member).group_id, None)
    groups, _ = capped_split(available, {gid: sum(caps.values()) for gid, caps in room.items()})
    for gid, count in groups.items():
        group = s.get(Group, gid)
        for mid, net in split_among_few(count, room[gid]).items():
            if net:
                out["offers"].append({"group": gid, "member": mid, "reserve_pieces": net,
                                      "pieces": ceil_div(net * BP, group.pass_rate_bp)})
    return out


def release(s: Session, order: Order, day: date, revision: int, offers: list[dict], actor: str) -> list[Transfer]:
    from .production import progress_report

    lock_order(s, order)
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError("reserve work requires an order in production")
    current = plan(s, order, day, progress_report(s, order, day), receipts(s, order))
    if not offers or revision != current["revision"] or offers != current["offers"]:
        raise WorkflowError("the reserve plan has changed or has no capacity. Refresh the order")
    rows = [Transfer(order_id=order.id, proposed_on=day, to_member=x["member"],
                     pieces=x["pieces"], reserve_pieces=x["reserve_pieces"]) for x in offers]
    s.add_all(rows)
    s.flush()
    record(s, "reserve.offered", actor, {"order": order.id, "day": day.isoformat(),
                                        "offers": [x | {"transfer": t.id} for x, t in zip(offers, rows)]})
    return rows


def withdraw(s: Session, order: Order, ids: list[int], actor: str) -> int:
    """Return only unanswered offers. Never undo a member's accepted commitment."""
    lock_order(s, order)
    offers = pending(s, order.id)
    if not offers or sorted(ids) != sorted(t.id for t in offers):
        raise WorkflowError("the pending offers have changed. Refresh the order")
    for t in offers:
        t.status = TransferStatus.LAPSED
    released = sum(t.reserve_pieces for t in offers)
    record(s, "reserve.withdrawn", actor, {"order": order.id, "transfers": ids, "pieces": released})
    return released


def answer(s: Session, order: Order, t: Transfer, accept: bool, day: date) -> Transfer:
    """Called under the order lock. The reserve is debited only after an explicit yes."""
    from .production import progress_report

    net = t.reserve_pieces
    m = s.get(Member, t.to_member)
    if not accept:
        t.status = TransferStatus.DECLINED
    else:
        deliveries = receipts(s, order)
        room = _room(s, order, day, progress_report(s, order, day), {d.group_id for d in deliveries}, set(), m.id)
        if (order.status != OrderStatus.IN_PRODUCTION or day < t.proposed_on
                or net > totals(order, deliveries)["reserve"] or net > room.get(m.group_id, {}).get(m.id, 0)):
            raise WorkflowError("reserve offer no longer fits the remaining work. Ask the federation to withdraw it")
        share = next(gs for gs in order.shares if gs.group_id == m.group_id)
        a = s.scalar(select(Assignment).where(Assignment.order_id == order.id, Assignment.member_id == m.id))
        a.accepted += t.pieces
        a.proposed = a.accepted
        share.proposed += net
        order.reserve -= net
        t.status = TransferStatus.ACCEPTED
    record(s, f"reserve.{t.status}", m.id, {"order": order.id, "transfer": t.id, "group": m.group_id,
                                          "pieces": t.pieces, "reserve_pieces": net, "remaining": order.reserve})
    return t
