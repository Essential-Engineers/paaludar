"""An advance for material before the buyer pays (D4, K-02, K-03). Provisional defaults, see
docs/for-you.md: the federation lends, up to the group's accepted pieces x material per piece, into
the group's account; its leader accepts or declines; nothing is paid before her yes.

Repayment comes out of the material line the payout already deducts (the federation keeps that line
today; nothing pays it out), so repaid = min(advance, material charged) and no member's share moves.
Any rest, material bought for pieces never handed in, stays outstanding against the group and is
not taken from members.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .core.money import format_inr
from .disbursements import destination
from .models import (
    Advance,
    AdvanceStatus,
    Assignment,
    Delivery,
    Group,
    Member,
    Order,
    OrderStatus,
    Payout,
)
from .payers import Payer
from .services import WorkflowError, going, record

OPEN = (OrderStatus.SPLIT_APPROVED, OrderStatus.IN_PRODUCTION)


def _group(s: Session, o: Order, group_id: str) -> Group:
    g = s.get(Group, group_id)
    if g is None or g.federation_id != o.federation_id:
        raise WorkflowError("unknown group")
    return g


def get(s: Session, o: Order, group_id: str) -> Advance | None:
    return s.scalars(select(Advance).where(Advance.order_id == o.id, Advance.group_id == group_id)).first()


def cap(s: Session, o: Order, group_id: str) -> int:
    """Material for every piece the group's members have accepted."""
    pieces = s.scalar(select(func.coalesce(func.sum(Assignment.accepted), 0)).join(Member).where(
        Assignment.order_id == o.id, Member.group_id == group_id))
    return pieces * o.material_per_piece


def _delivered(s: Session, o: Order, group_id: str) -> bool:
    return s.scalar(select(Delivery.id).where(Delivery.order_id == o.id, Delivery.group_id == group_id)) is not None


def offer(s: Session, o: Order, group_id: str, amount: int, actor: str) -> Advance:
    _group(s, o, group_id)
    if not actor.startswith(f"{o.federation_id}:"):
        raise WorkflowError("only the order's federation can offer an advance")
    if o.status not in OPEN:
        raise WorkflowError(f"order is {o.status}; an advance is for starting work")
    going(o)
    if o.checked:
        raise WorkflowError("the federation buys the material for this order, so the group needs no advance for it")
    if _delivered(s, o, group_id):
        raise WorkflowError("the group has delivered; an advance is for starting work")
    limit = cap(s, o, group_id)
    if limit <= 0:
        raise WorkflowError("no pieces accepted in this group yet")
    if not 0 < amount <= limit:
        raise WorkflowError(f"an advance is 1 paise to Rs {format_inr(limit)} (material for the accepted pieces)")
    a = get(s, o, group_id)
    if a is not None and a.status != AdvanceStatus.DECLINED:
        raise WorkflowError(f"an advance is already {a.status}")
    if a is None:
        a = Advance(order_id=o.id, group_id=group_id, lender="federation", amount=amount, offered_by=actor)
        s.add(a)
    else:  # offered again after she declined
        a.amount, a.offered_by, a.status, a.answered_by = amount, actor, AdvanceStatus.OFFERED, None
    s.flush()
    record(s, "advance.offered", actor, {"order": o.id, "group": group_id, "lender": a.lender, "amount": amount,
                                         "cap": limit})
    return a


def respond(s: Session, o: Order, group_id: str, accept: bool, leader: str, payer: Payer) -> Advance:
    g, a = _group(s, o, group_id), get(s, o, group_id)
    if g.leader_id != leader:
        raise WorkflowError("only the group's leader can answer the advance")
    if a is None or a.status != AdvanceStatus.OFFERED:
        raise WorkflowError("no advance is waiting for an answer")
    if _delivered(s, o, group_id):
        raise WorkflowError("the group has delivered; the offer has lapsed")
    going(o)
    a.status, a.answered_by = (AdvanceStatus.ACCEPTED if accept else AdvanceStatus.DECLINED), leader
    record(s, "advance.accepted" if accept else "advance.declined", leader,
           {"order": o.id, "group": group_id, "amount": a.amount})
    if accept:
        _pay(s, a, g, leader, payer)
    s.flush()
    return a


def retry(s: Session, o: Order, group_id: str, actor: str, payer: Payer) -> Advance:
    g, a = _group(s, o, group_id), get(s, o, group_id)
    if not actor.startswith(f"{o.federation_id}:"):
        raise WorkflowError("only the order's federation can retry the advance")
    if a is None or a.status != AdvanceStatus.ACCEPTED or a.pay_status != "failed":
        raise WorkflowError("no failed advance payment to retry")
    _pay(s, a, g, actor, payer)
    s.flush()
    return a


def _pay(s: Session, a: Advance, g: Group, actor: str, payer: Payer) -> None:
    a.attempts += 1
    to, key = destination(g), f"paaludar-advance{a.id}-try{a.attempts}"
    res = payer.send(key, a.amount, to) if to else None
    a.pay_status = res.status if res else "failed"
    a.pay_ref, a.pay_to = (res.provider_ref if res else None), (to.masked if to else "-")
    a.pay_reason = res.reason if res else "the group has no bank account on record"
    record(s, "advance.transfer", actor, {"order": a.order_id, "group": a.group_id, "amount": a.amount, "to": a.pay_to,
                                          "provider": payer.name, "ref": a.pay_ref, "key": key, "attempt": a.attempts,
                                          "status": a.pay_status, "reason": a.pay_reason})


def repaid(a: Advance | None, material: int) -> int:
    """What the payout's material line repays: only money that reached the group counts."""
    if a is None or a.status != AdvanceStatus.ACCEPTED or a.pay_status != "processed":
        return 0
    return min(a.amount, material)


def view(s: Session, o: Order, group_id: str) -> dict:
    """For the screens. Repaid is known once the payout is prepared."""
    a = get(s, o, group_id)
    p = s.scalars(select(Payout).where(Payout.order_id == o.id, Payout.group_id == group_id)).first()
    out = {"cap": cap(s, o, group_id), "cap_inr": format_inr(cap(s, o, group_id)), "can_offer": False}
    out["can_offer"] = not o.checked and o.status in OPEN and o.cancelled_at is None and not _delivered(s, o, group_id) and out["cap"] > 0 and (
        a is None or a.status == AdvanceStatus.DECLINED)
    if a is None:
        return out | {"advance": None}
    back = repaid(a, p.material) if p else 0
    lent = a.amount if a.pay_status == "processed" else 0
    return out | {"advance": {
        "lender": a.lender, "amount": a.amount, "amount_inr": format_inr(a.amount), "status": a.status,
        "paid": a.pay_status, "to": a.pay_to, "reason": a.pay_reason,
        "repaid_inr": format_inr(back) if p else None, "outstanding_inr": format_inr(lent - back) if p else None}}
