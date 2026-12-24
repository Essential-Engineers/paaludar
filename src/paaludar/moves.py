"""Pieces that a member can't make: offered to others in her group, or given back to the federation.

A leader (or the office bearer) starts it, for one member. Nobody is given work here: each woman asked
says yes on a call, or in person to her leader. What the group can't make goes back to the federation's
reserve, from where it is offered to members of any group who are ahead.
"""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import workload
from .core.allocation import split_among_few
from .core.money import BP
from .models import (Absence, Assignment, AssignmentStatus, Delivery, Group, Handover, Member, Order, OrderStatus, Transfer,
                     TransferStatus)
from .services import WorkflowError, days_free, going, lock_order, member_room, record, unanswered, works_on

# Why pieces are taken back from someone who never answered. Fixed words: the record keeps no private details.
SILENT = {"no_answer": "phoned and visited, no answer", "left": "she has left the group", "away": "she is away and can't be reached"}


def open_moves(s: Session, order_id: int, member_id: str | None = None, giver: str | None = None) -> list[Transfer]:
    """Offers still waiting for an answer: all, those made to `member_id`, or those of `giver`'s pieces."""
    q = select(Transfer).where(Transfer.order_id == order_id, Transfer.status == TransferStatus.PROPOSED)
    if member_id is not None:
        q = q.where(Transfer.to_member == member_id)
    if giver is not None:
        q = q.where(Transfer.from_member == giver)
    return list(s.scalars(q.order_by(Transfer.id)))


def delivered(s: Session, order: Order, group_id: str) -> bool:
    return s.scalar(select(Delivery.id).where(Delivery.order_id == order.id, Delivery.group_id == group_id)) is not None


def assignment(s: Session, order: Order, member_id: str) -> Assignment | None:
    return s.scalars(select(Assignment).where(Assignment.order_id == order.id, Assignment.member_id == member_id)).first()


def handed_in(s: Session, order: Order, member_id: str) -> bool:
    return s.scalar(select(Handover.id).where(Handover.order_id == order.id, Handover.member_id == member_id)) is not None


def gave_away(s: Session, order: Order, member_id: str) -> bool:
    """Someone took over some of her pieces: she has more than she can do already."""
    return s.scalar(select(Transfer.id).where(Transfer.order_id == order.id, Transfer.from_member == member_id,
                                              Transfer.status == TransferStatus.ACCEPTED).limit(1)) is not None


def away(s: Session, order: Order, member_id: str, day: date) -> bool:
    """She has reported days off that are not over yet."""
    return any(a.start + timedelta(days=a.days) > day for a in s.scalars(
        select(Absence).where(Absence.order_id == order.id, Absence.member_id == member_id)))


def _check(s: Session, order: Order, group: Group, actor: str) -> None:
    lock_order(s, order)
    if actor != group.leader_id and not actor.startswith(f"{group.federation_id}:"):
        raise WorkflowError("only the group's leader or the federation can move its pieces")
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    going(order)
    if delivered(s, order, group.id):
        raise WorkflowError("the group has delivered")


def _left(s: Session, order: Order, member_id: str) -> int:
    """Pieces in her name that she hasn't made and nobody else has been offered."""
    from .production import _made

    a = assignment(s, order, member_id)
    if a is None or not a.accepted or handed_in(s, order, member_id):
        return 0
    return max(a.accepted - _made(s, order.id, member_id) - sum(t.pieces for t in open_moves(s, order.id, giver=member_id)), 0)


def options(s: Session, order: Order, member: Member, day: date) -> dict:
    """What can be moved off her, who could be asked, and a suggestion. Room is what each can add by her
    measured rate in the days left, after the work she already has."""
    left = _left(s, order, member.id)
    busy = workload.busy(s, order.federation_id, day)  # counts this order too: what she already owes on it
    days, rows = days_free(order, day), []
    if left:
        for m in member.group.members:
            a = assignment(s, order, m.id)
            if (m.id == member.id or not works_on(m, order.trade) or handed_in(s, order, m.id) or away(s, order, m.id, day)
                    or (a is not None and unanswered(a)) or open_moves(s, order.id, m.id)):
                continue
            said_no = s.scalar(select(Transfer.id).where(
                Transfer.order_id == order.id, Transfer.from_member == member.id, Transfer.to_member == m.id,
                Transfer.status == TransferStatus.DECLINED).limit(1)) is not None
            declined = said_no or (a is not None and a.status == AssignmentStatus.DECLINED)
            rows.append({"id": m.id, "name": m.name, "has": (a.accepted if a else 0) or 0, "room": member_room(m, days, busy),
                         "declined": declined})
    plan = split_among_few(left, {r["id"]: r["room"] for r in rows if not r["declined"]})
    return {"member": member.id, "name": member.name, "left": left,
            "offers": [{"to": t.to_member, "name": s.get(Member, t.to_member).name, "pieces": t.pieces, "id": t.id}
                       for t in open_moves(s, order.id, giver=member.id)],
            "people": [r | {"suggest": plan.get(r["id"], 0)} for r in rows]}


def offer(s: Session, order: Order, member: Member, numbers: dict[str, int], day: date, actor: str) -> list[Transfer]:
    """Offer some of her pieces to others in her group. They stay in her name until someone says yes."""
    _check(s, order, member.group, actor)
    numbers = {k: n for k, n in numbers.items() if n}
    if not numbers or any(n < 0 for n in numbers.values()):
        raise WorkflowError("say how many pieces to offer, and to whom")
    now = options(s, order, member, day)
    if (total := sum(numbers.values())) > now["left"]:
        raise WorkflowError(f"she has {now['left']} pieces left to move, not {total}")
    if unknown := set(numbers) - {r["id"] for r in now["people"]}:
        raise WorkflowError(f"these members can't be asked now: {', '.join(sorted(unknown))}")
    settle_extra(assignment(s, order, member.id))
    rows = [Transfer(order_id=order.id, from_member=member.id, to_member=k, pieces=n, proposed_on=day)
            for k, n in sorted(numbers.items())]
    s.add_all(rows)
    s.flush()
    record(s, "moves.offered", actor, {"order": order.id, "group": member.group_id, "from": member.id, "pieces": total,
                                       "offers": {t.to_member: t.pieces for t in rows}})
    return rows


def withdraw(s: Session, t: Transfer, actor: str) -> None:
    """Take back an offer nobody has answered, so the pieces can be offered to someone else."""
    order, giver = s.get(Order, t.order_id), s.get(Member, t.from_member) if t.from_member else None
    if giver is None:
        raise WorkflowError("the federation withdraws reserve offers")
    _check(s, order, giver.group, actor)
    s.refresh(t)
    if t.status != TransferStatus.PROPOSED:
        raise WorkflowError(f"transfer is {t.status}")
    lapse(s, t, "withdrawn", actor)


def lapse(s: Session, t: Transfer, reason: str, actor: str = "system") -> None:
    t.status = TransferStatus.LAPSED
    record(s, "reserve.lapsed" if t.reserve_pieces else "transfer.lapsed", actor,
           {"order": t.order_id, "transfer": t.id, "reason": reason})


def settle_extra(a: Assignment | None) -> None:
    """She was asked for more than she had agreed to and didn't answer: her agreed number stands."""
    if a is not None and a.status == AssignmentStatus.PROPOSED and a.accepted:
        a.proposed, a.status = a.accepted, AssignmentStatus.ACCEPTED


def free(s: Session, a: Assignment, why: str, actor: str, day: date | None = None) -> dict[str, int]:
    """She never answered her number: her pieces are offered to the others, as if she had said no. If she
    was only being asked for more, the number she agreed to stands."""
    from .services import respond

    if why not in SILENT:
        raise WorkflowError(f"why must be one of {', '.join(SILENT)}")
    order, m = s.get(Order, a.order_id), s.get(Member, a.member_id)
    _check(s, order, m.group, actor)
    s.refresh(a)
    if a.status != AssignmentStatus.PROPOSED:
        raise WorkflowError(f"assignment is {a.status}")
    record(s, "member.freed", actor, {"order": order.id, "group": m.group_id, "member": m.id, "pieces": a.proposed - (a.accepted or 0),
                                      "why": why})
    return respond(s, a, a.accepted or 0, day, via=actor)


def missing(s: Session, order: Order, group_id: str) -> int:
    """Good pieces of the group's share that no member has: nobody in the group had room, or someone
    said no late. 0 while a member still has to answer."""
    share = next((gs.proposed for gs in order.shares if gs.group_id == group_id), 0)
    rows = _rows(s, order, group_id)
    if not rows or any(unanswered(a) or a.status == AssignmentStatus.PROPOSED for a in rows):
        return 0
    return max(share - sum(a.accepted or 0 for a in rows) * s.get(Group, group_id).pass_rate_bp // BP, 0)


def _rows(s: Session, order: Order, group_id: str) -> list[Assignment]:
    return list(s.scalars(select(Assignment).join(Member).where(Assignment.order_id == order.id, Member.group_id == group_id)))


def give_back(s: Session, order: Order, group_id: str, actor: str, member: Member | None = None, pieces: int | None = None) -> int:
    """What the group can't make goes back to the federation's reserve: `pieces` of one member's (all she
    hasn't made, if not said), and whatever part of the share no member has."""
    from .delivery import finish

    group = s.get(Group, group_id)
    if group is None:
        raise WorkflowError("unknown group")
    _check(s, order, group, actor)
    share = next((gs for gs in order.shares if gs.group_id == group_id and gs.proposed), None)
    rows = _rows(s, order, group_id)
    if share is None or not rows:
        raise WorkflowError("the group has no pieces to give back")
    if any(unanswered(a) for a in rows):
        raise WorkflowError("wait until every member has answered")
    if member is not None:
        left = _left(s, order, member.id)
        n = left if pieces is None else pieces
        if member.group_id != group_id or not 0 < n <= left:
            raise WorkflowError(f"she has {left} pieces left to give back")
        a = assignment(s, order, member.id)
        settle_extra(a)
        a.accepted -= n
        a.proposed = a.accepted
    before = share.proposed
    share.proposed = min(before, sum(a.accepted or 0 for a in rows) * group.pass_rate_bp // BP)
    if (back := before - share.proposed) <= 0 and member is None:
        raise WorkflowError("members have the whole of the group's share")
    order.reserve += back
    record(s, "moves.given_back", actor, {"order": order.id, "group": group_id, "member": member.id if member else None,
                                          "pieces": back, "reserve": order.reserve})
    s.flush()
    finish(s, order, actor)
    return back
