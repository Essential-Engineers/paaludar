"""Order workflow: glue between the database and the pure functions in core/.

Every state change writes an event. Steps that change someone's work or money
take the actor who said yes.
"""

from datetime import UTC, date, datetime
from statistics import median

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from . import briefing, trades, workload
from .core import allocation, capacity, costing, ledger
from .core.money import BP
from .models import (
    Assignment,
    AssignmentStatus,
    Event,
    Federation,
    Group,
    GroupShare,
    Member,
    Order,
    OrderStatus,
)

NEW_GROUP_ORDERS = 2  # a group with fewer delivered orders counts as new
PACKING_DAYS = 1


class WorkflowError(ValueError):
    pass


# ---- event log ----

def record(s: Session, kind: str, actor: str, payload: dict) -> Event:
    s.execute(text("SELECT pg_advisory_xact_lock(4242)"))  # one writer at a time keeps seq gapless
    last = s.scalars(select(Event).order_by(Event.seq.desc()).limit(1)).first()
    prev = None if last is None else ledger.Entry(last.seq, last.ts, last.kind, last.payload, last.prev_hash, last.hash)
    e = ledger.make_entry(prev, datetime.now(UTC).isoformat(), kind, {"actor": actor, **payload})
    row = Event(seq=e.seq, ts=e.ts, kind=e.kind, payload=e.payload, prev_hash=e.prev_hash, hash=e.hash)
    s.add(row)
    s.flush()
    return row


def verify_log(s: Session) -> tuple[int, int | None]:
    rows = s.scalars(select(Event).order_by(Event.seq)).all()
    entries = [ledger.Entry(r.seq, r.ts, r.kind, r.payload, r.prev_hash, r.hash) for r in rows]
    return len(entries), ledger.verify(entries)


# ---- capacity ----

def lock_order(s: Session, order: Order) -> None:
    """Serialize changes to receipts, reserve offers and accepted quantities for this order."""
    s.refresh(order, with_for_update=True)
    s.expire(order, ["shares"])


def days_free(order: Order, today: date | None = None) -> int:
    return max(((order.due - (today or date.today())).days) - PACKING_DAYS, 0)


def member_rate(m: Member) -> int:
    return m.measured_rate if m.measured_rate is not None else capacity.starting_rate(m.declared_rate)


def member_cap(m: Member, days: int) -> capacity.MemberCapacity:
    return capacity.MemberCapacity(m.id, member_rate(m), days, m.reliability_bp)


def works_on(m: Member, trade: str) -> bool:
    """She can be given work on an order of this trade: it is one of hers and she is active."""
    return m.status == "active" and trade in (m.trades or [])


def makers(g: Group, trade: str) -> list[Member]:
    return [m for m in g.members if works_on(m, trade)]


def member_owed(m: Member, days: int, busy: workload.Busy | None) -> int:
    """Pieces she must make in these days for orders she already accepted."""
    if busy is None:
        return 0
    return capacity.owed_by(days, member_rate(m) * m.reliability_bp, busy.members.get(m.id, []))


def member_room(m: Member, days: int, busy: workload.Busy | None = None) -> int:
    return max(capacity.member_pieces(member_cap(m, days)) - member_owed(m, days, busy), 0)


def group_cap(g: Group, days: int, trade: str = "tailoring", busy: workload.Busy | None = None) -> int:
    """Good pieces the group can add in these days, after the work it already owes on other orders."""
    pieces = sum(member_room(m, days, busy) for m in makers(g, trade)) * g.pass_rate_bp // BP
    unsplit = busy.groups.get(g.id, []) if busy else []
    if unsplit:  # approved for the group, not yet split among members
        rate = sum(member_rate(m) * m.reliability_bp // BP for m in makers(g, trade)) * g.pass_rate_bp
        pieces -= capacity.owed_by(days, rate, unsplit)
    if g.checks_per_day is not None:
        waiting = unsplit + [x for m in g.members for x in (busy.members.get(m.id, []) if busy else [])]
        checks = g.checks_per_day * days - capacity.owed_by(days, g.checks_per_day * BP, waiting)
        pieces = min(pieces, checks)
    return max(pieces, 0)


# ---- costing ----

def quote(s: Session, order: Order, daily_wage: int, margin_bp: int) -> costing.Quote:
    if order.status not in (OrderStatus.DRAFT, OrderStatus.COSTED):
        raise WorkflowError(f"order is {order.status}; it was costed before the split")
    members = [m for m in s.scalars(select(Member).join(Group).where(Group.federation_id == order.federation_id))
               if works_on(m, order.trade)]
    if not members:
        raise WorkflowError(f"no active member of this federation does {trades.label(order.trade).lower()}")
    inputs = costing.CostInputs(
        quantity=order.quantity,
        material_per_piece=order.material_per_piece,
        daily_wage=daily_wage,
        pieces_per_day=int(median(member_rate(m) for m in members)),
        overhead_total=order.overhead_total,
        margin_bp=margin_bp,
    )
    q = costing.quote(inputs, order.price_per_piece)
    order.status = OrderStatus.COSTED
    record(s, "order.costed", "system", {"order": order.id, **q.__dict__, "daily_wage": daily_wage})
    return q


# ---- split across groups ----

def propose_group_split(s: Session, order: Order, today: date | None = None) -> allocation.OrderSplit:
    if order.status not in (OrderStatus.COSTED, OrderStatus.SPLIT_PROPOSED):
        raise WorkflowError(f"order is {order.status}; cost it first")
    days = days_free(order, today)
    every = s.scalars(select(Group).where(Group.federation_id == order.federation_id).order_by(Group.id)).all()
    groups = [g for g in every if makers(g, order.trade)]
    left_out = [g for g in every if not makers(g, order.trade)]
    if not groups:
        raise WorkflowError(f"no group in this federation has an active member who does {trades.label(order.trade).lower()}")
    busy = workload.busy(s, order.federation_id, today, besides=order.id)
    inputs = [allocation.GroupInput(g.id, group_cap(g, days, order.trade, busy), g.delivered_orders < NEW_GROUP_ORDERS)
              for g in groups]
    # A later round makes only what is still missing: a reserve there would leave a few pieces over every time.
    # With one group there is nobody to run ahead of it, and the order would come up short by the reserve.
    whole = order.parent_id is not None or sum(i.capacity > 0 for i in inputs) < 2
    split = allocation.split_order(order.quantity, inputs, **({"reserve_bp": 0} if whole else {}))
    split.notes += [f"{g.name} left out: no active member does {trades.label(order.trade).lower()}" for g in left_out]
    split.notes += [f"{g.name} is also working on order {', '.join(map(str, sorted(busy.orders[g.id])))}: that work is counted first"
                    for g in groups if g.id in busy.orders]
    for gs in list(order.shares):
        s.delete(gs)
    s.flush()
    for gi in inputs:
        s.add(GroupShare(order_id=order.id, group_id=gi.group_id, capacity=gi.capacity, proposed=split.shares[gi.group_id]))
    order.reserve = split.reserve
    order.status = OrderStatus.SPLIT_PROPOSED
    record(s, "order.split_proposed", "system", {
        "order": order.id, "days": days, "shares": split.shares,
        "reserve": split.reserve, "unplaced": split.unplaced, "notes": split.notes,
        "trade": order.trade, "left_out": [g.id for g in left_out],
    })
    s.flush()
    s.refresh(order)
    return split


def approve_group_split(s: Session, order: Order, approver: str) -> None:
    if order.status != OrderStatus.SPLIT_PROPOSED:
        raise WorkflowError(f"order is {order.status}; nothing to approve")
    # Two orders may be proposed against the same free days. The first approval takes them.
    s.scalars(select(Federation).where(Federation.id == order.federation_id).with_for_update()).one()
    proposed = s.scalar(select(func.max(Event.seq)).where(
        Event.kind == "order.split_proposed", Event.payload["order"].as_integer() == order.id)) or 0
    mine = {gs.group_id for gs in order.shares if gs.proposed}
    for e in s.scalars(select(Event).where(Event.kind == "order.split_approved", Event.seq > proposed)):
        if e.payload["order"] != order.id and mine & {g for g, n in e.payload["shares"].items() if n}:
            raise WorkflowError(f"order {e.payload['order']} has since taken some of these groups' time; propose the split again")
    for gs in order.shares:
        gs.approved_by = approver
    order.status = OrderStatus.SPLIT_APPROVED
    record(s, "order.split_approved", approver, {"order": order.id, "shares": {gs.group_id: gs.proposed for gs in order.shares}})


# ---- split within a group ----

def propose_member_split(s: Session, order: Order, group_id: str, leader: str, today: date | None = None) -> dict[str, int]:
    if order.status not in (OrderStatus.SPLIT_APPROVED, OrderStatus.IN_PRODUCTION):
        raise WorkflowError("group split is not approved yet")
    going(order)
    share = next((gs for gs in order.shares if gs.group_id == group_id), None)
    if share is None or not share.proposed:
        raise WorkflowError("group has no share in this order")
    group = s.get(Group, group_id)
    if group.leader_id != leader:
        raise WorkflowError("only the group's leader can split its share")
    from . import materials

    if why := briefing.holds(s, order, group_id) or materials.holds(s, order, group_id):
        raise WorkflowError(why)
    answered = s.scalars(select(Assignment.member_id).join(Member).where(
        Assignment.order_id == order.id, Member.group_id == group_id,
        or_(Assignment.accepted.is_not(None), Assignment.status != AssignmentStatus.PROPOSED))).all()
    if answered:
        raise WorkflowError(f"{len(answered)} members have answered; change numbers by moving work instead")
    days = days_free(order, today)
    busy = workload.busy(s, order.federation_id, today, besides=order.id)
    caps = {m.id: member_room(m, days, busy) for m in makers(group, order.trade)}
    # Members make extra to cover the group's expected rejects.
    target = -(-share.proposed * 10_000 // group.pass_rate_bp)
    shares, unplaced = allocation.capped_split(target, caps)
    for m_id, n in shares.items():
        a = s.scalars(select(Assignment).where(Assignment.order_id == order.id, Assignment.member_id == m_id)).first()
        if a is None:
            a = Assignment(order_id=order.id, member_id=m_id, capacity=caps[m_id], proposed=n)
            s.add(a)
        else:
            a.capacity, a.proposed, a.accepted, a.status = caps[m_id], n, None, AssignmentStatus.PROPOSED
    order.status = OrderStatus.IN_PRODUCTION
    order.started_on = order.started_on or today or date.today()
    record(s, "group.split_proposed", leader, {"order": order.id, "group": group_id, "target": target, "shares": shares, "unplaced": unplaced})
    return shares


def adjust_member_split(s: Session, order: Order, group_id: str, leader: str, numbers: dict[str, int]) -> list[str]:
    """The leader moves pieces between members before they are asked: only numbers still waiting for
    the member's answer, and the group's total stays the same. She hears her new number on her
    accept call. Returns members now asked for more than their measured capacity (allowed: the
    leader may know better, but she should see it)."""
    group = s.get(Group, group_id)
    if group is None or group.leader_id != leader:
        raise WorkflowError("only the group's leader can change its members' numbers")
    rows = {a.member_id: a for a in s.scalars(select(Assignment).join(Member).where(
        Assignment.order_id == order.id, Member.group_id == group_id, Assignment.member_id.in_(numbers)))}
    if missing := sorted(set(numbers) - set(rows)):
        raise WorkflowError(f"not in this group's split: {', '.join(missing)}")
    if answered := sorted(m for m, a in rows.items() if a.status != AssignmentStatus.PROPOSED):
        raise WorkflowError(f"already answered, so her number can't change: {', '.join(answered)}")
    if any(n < 0 for n in numbers.values()):
        raise WorkflowError("a number cannot be negative")
    before = {m: a.proposed for m, a in rows.items()}
    if sum(numbers.values()) != sum(before.values()):
        raise WorkflowError(f"the numbers must still add up to {sum(before.values())}, not {sum(numbers.values())}")
    for m, n in numbers.items():
        rows[m].proposed = n
    record(s, "group.split_adjusted", leader, {"order": order.id, "group": group_id, "before": before, "after": numbers})
    return sorted(m for m, n in numbers.items() if n > rows[m].capacity)


def now() -> datetime:
    return datetime.now(UTC)


def going(order: Order) -> None:
    """Refuse new work on an order that has been cancelled."""
    if order.cancelled_at is not None:
        raise WorkflowError("the order is cancelled; only finished pieces are handed in now")


def unanswered(a: Assignment) -> bool:
    """She has never said a number. Someone asked for more on top of a yes is not unanswered."""
    return a.status == AssignmentStatus.PROPOSED and a.accepted is None


def _can_take(s: Session, order: Order, p: Assignment, day: date | None) -> int:
    """The most pieces this member could have in her name now. Never someone who has handed in, said no,
    reported days off, gave some of hers to others, or whose number is waiting on another offer. `day` None: no check against the calendar."""
    from . import moves
    from .production import _made

    has = p.accepted if p.accepted is not None else p.proposed
    if (p.status == AssignmentStatus.DECLINED or moves.handed_in(s, order, p.member_id)
            or moves.open_moves(s, order.id, p.member_id) or moves.open_moves(s, order.id, giver=p.member_id)
            or moves.gave_away(s, order, p.member_id)):
        return has
    if day is None:
        return p.capacity
    m = s.get(Member, p.member_id)
    if moves.away(s, order, p.member_id, day) or m.status != "active":
        return has
    busy = workload.busy(s, order.federation_id, day, besides=order.id)
    return min(p.capacity, _made(s, order.id, p.member_id) + member_room(m, days_free(order, day), busy))


def respond(s: Session, a: Assignment, accept: int, day: date | None = None, via: str | None = None) -> dict[str, int]:
    """Member accepts her number, or a smaller one. The difference is offered to members with
    spare capacity; their assignments go back to PROPOSED until they accept. `via`: who entered it,
    when she told someone in person."""
    from . import moves
    from .production import _made

    order, group_id = s.get(Order, a.order_id), s.get(Member, a.member_id).group_id
    lock_order(s, order)
    s.refresh(a)
    if a.status != AssignmentStatus.PROPOSED:
        raise WorkflowError(f"assignment is {a.status}")
    if not 0 <= accept <= a.proposed:
        raise WorkflowError(f"can accept 0 to {a.proposed}")
    going(order)
    if moves.delivered(s, order, group_id):
        raise WorkflowError("the group has delivered; its numbers are final")
    accept = max(accept, _made(s, order.id, a.member_id))  # asked for more, she can't give up what she has made
    a.accepted = accept
    a.status = AssignmentStatus.ACCEPTED if accept else AssignmentStatus.DECLINED
    offers: dict[str, int] = {}
    if accept < a.proposed:
        peers = s.scalars(
            select(Assignment).join(Member).where(Assignment.order_id == a.order_id, Member.group_id == group_id)
        ).all()
        shares = {p.member_id: (p.accepted if p.accepted is not None else p.proposed) for p in peers}
        shares[a.member_id] = a.proposed
        caps = {p.member_id: _can_take(s, order, p, day) for p in peers}
        _, offers, unplaced = allocation.rebalance(shares, caps, a.member_id, accept)
        a.capacity = accept  # she said this is what she can do; don't offer pieces back to her
        for p in peers:
            if p.member_id in offers:
                p.proposed = shares[p.member_id] + offers[p.member_id]
                p.status = AssignmentStatus.PROPOSED
        record(s, "member.offers", "system", {"order": a.order_id, "from": a.member_id, "offers": offers, "unplaced": unplaced})
    record(s, "member.responded", a.member_id, {"order": a.order_id, "proposed": a.proposed, "accepted": accept}
           | ({"entered_by": via} if via else {}))
    return offers


def group_progress(s: Session, order_id: int) -> list[dict]:
    rows = s.execute(
        select(Member.group_id, Assignment.status, func.count(), func.sum(Assignment.proposed))
        .join(Member).where(Assignment.order_id == order_id)
        .group_by(Member.group_id, Assignment.status).order_by(Member.group_id)
    ).all()
    return [{"group": g, "status": st, "members": n, "pieces": int(p or 0)} for g, st, n, p in rows]
