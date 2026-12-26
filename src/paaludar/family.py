"""A buyer's order and the later rounds that make its missing pieces, and what the buyer owes over all of them.

When the groups deliver fewer pieces than the buyer ordered, the office bearer can open another round: a
linked order for the rest, with its own date, split and deliveries. The buyer still has one order: one
page, one count of accepted pieces and one account of money.

An order can also be cancelled, by the buyer's wish or because the federation can't deliver. Nobody is asked
for more work after that; pieces already made are handed in, received by the buyer and paid for as usual.
"""

from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import moves, services
from .core.money import format_inr
from .models import (Assignment, AssignmentStatus, BuyerDeduction, BuyerPayment, CheckIn, Delivery, Event, Handover, Material, Member,
                     Order, OrderStatus)
from .services import WorkflowError, lock_order, record

WORDS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


def root(s: Session, order: Order) -> Order:
    return s.get(Order, order.parent_id) if order.parent_id else order


def rounds(s: Session, order: Order) -> list[Order]:
    """The buyer's order, then its later rounds, oldest first."""
    top = order.parent_id or order.id
    return list(s.scalars(select(Order).where(or_(Order.id == top, Order.parent_id == top)).order_by(Order.id)))


def ids(s: Session, order_id: int) -> list[int]:
    o = s.get(Order, order_id)
    return [x.id for x in rounds(s, o)] if o is not None else [order_id]


def number(s: Session, order: Order) -> int:
    """1 for the order itself, 2 for its second round."""
    return 1 if order.parent_id is None else [o.id for o in rounds(s, order)].index(order.id) + 1


def word(k: int) -> str:
    return WORDS[k - 1] if k <= len(WORDS) else "next"


def accepted(s: Session, orders: list[Order]) -> int:
    return int(s.scalar(select(func.coalesce(func.sum(Delivery.accepted), 0)).where(Delivery.order_id.in_([o.id for o in orders]))))


def outstanding(s: Session, order: Order) -> int:
    fam = rounds(s, order)
    return max(fam[0].quantity - accepted(s, fam), 0)


def money(s: Session, order: Order) -> dict:
    """What the buyer owes and has paid, in paise, over every round. Both the office's and the buyer's
    pages take their sums from here."""
    fam = rounds(s, order)
    all_ids = [o.id for o in fam]
    value = accepted(s, fam) * fam[0].price_per_piece
    deducted = int(s.scalar(select(func.coalesce(func.sum(BuyerDeduction.amount), 0)).where(BuyerDeduction.order_id.in_(all_ids))))
    paid = int(s.scalar(select(func.coalesce(func.sum(BuyerPayment.amount), 0)).where(BuyerPayment.order_id.in_(all_ids))))
    # The terms let the federation keep what it spent from money it already holds, never ask for more.
    kept = min(sum(o.cancel_kept or 0 for o in fam), max(paid - (value - deducted), 0))
    owed = value - deducted + kept - paid
    over = fam[-1].status in (OrderStatus.CANCELLED, OrderStatus.DELIVERED)
    return {"for_accepted": value, "deducted": deducted, "kept": kept, "paid": paid, "balance": max(owed, 0),
            "owed_back": max(-owed, 0) if over else 0}


def next_round(s: Session, order: Order, due: date, today: date, actor: str) -> Order:
    """An order for the pieces the buyer still hasn't got, on the same terms. The sample is approved already."""
    first = root(s, order)
    lock_order(s, first)
    fam = rounds(s, first)
    last, left = fam[-1], outstanding(s, first)
    if not actor.startswith(f"{first.federation_id}:"):
        raise WorkflowError("only the order's federation can open another round")
    if last.status != OrderStatus.PARTIAL:
        raise WorkflowError(f"the last round is {last.status}; another round comes after every group has closed its delivery")
    if not left:
        raise WorkflowError("the buyer has every piece")
    if (due - today).days < services.PACKING_DAYS + 2:
        raise WorkflowError("choose a later date: the groups need time to make and pack the pieces")
    wage = s.scalars(select(Event.payload).where(Event.kind == "order.costed", Event.payload["order"].as_integer() == first.id)
                     .order_by(Event.seq.desc()).limit(1)).first()
    o = Order(federation_id=first.federation_id, buyer=first.buyer, product=first.product, trade=first.trade, spec=first.spec,
              quantity=left, price_per_piece=first.price_per_piece, material_per_piece=first.material_per_piece,
              overhead_total=0, due=due, sample_photo=first.sample_photo, parent_id=first.id, checked=first.checked)
    s.add(o)
    s.flush()
    for m in s.scalars(select(Material).where(Material.order_id == first.id).order_by(Material.id)):  # the same list; amounts follow the split
        s.add(Material(order_id=o.id, name=m.name, unit=m.unit, per_piece=m.per_piece, waste_bp=m.waste_bp, added_by=actor))
    record(s, "order.next_round", actor, {"order": o.id, "of": first.id, "round": len(fam) + 1, "quantity": left, "due": due.isoformat()})
    services.quote(s, o, wage["daily_wage"], 1000)
    return o


def _made(s: Session, order: Order) -> dict[str, int]:
    return {m: int(n) for m, n in s.execute(select(CheckIn.member_id, func.sum(CheckIn.made)).where(
        CheckIn.order_id == order.id).group_by(CheckIn.member_id)).all()}


def cancel(s: Session, order: Order, by: str, reason: str, kept: int, actor: str) -> Order:
    """End the order. `kept`: what the federation has already spent beyond the pieces the buyer accepts, which
    the terms let it keep when the buyer cancels. Pieces nobody has reported yet are not counted."""
    from .delivery import finish

    lock_order(s, order)
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only the order's federation can cancel it")
    if by not in ("buyer", "federation"):
        raise WorkflowError("say who cancelled: the buyer or the federation")
    if order.cancelled_at is not None or order.status in (OrderStatus.DELIVERED, OrderStatus.PAID):
        raise WorkflowError(f"order is {'cancelled' if order.cancelled_at else order.status}; there is nothing to cancel")
    if rounds(s, order)[-1].id != order.id:
        raise WorkflowError("a later round is open; cancel that one")
    if not (reason := " ".join(reason.split())):
        raise WorkflowError("write the reason; the buyer reads it")
    if kept < 0 or (kept and by == "federation"):
        raise WorkflowError("when the federation can't deliver, it keeps nothing beyond the accepted pieces")
    if kept > (paid := money(s, order)["paid"]):
        raise WorkflowError(f"the buyer has paid Rs {format_inr(paid)}; you can't keep more than that")
    order.cancelled_at, order.cancelled_by, order.cancel_reason, order.cancel_kept = services.now(), by, reason[:300], kept
    record(s, "order.cancelled", actor, {"order": order.id, "by": by, "kept": kept, "was": order.status})
    if order.status != OrderStatus.IN_PRODUCTION:
        _end(s, order, actor)
        return order
    for t in moves.open_moves(s, order.id):
        moves.lapse(s, t, "order cancelled", actor)
    made, handed = _made(s, order), set(s.scalars(select(Handover.member_id).where(Handover.order_id == order.id)))
    for a in s.scalars(select(Assignment).where(Assignment.order_id == order.id)):
        if a.member_id in handed:
            continue
        # With pieces made, her agreed number stays the most she can hand in; without, she is done.
        a.accepted = (a.accepted or 0) if made.get(a.member_id) else 0
        a.proposed = a.accepted
        a.status = AssignmentStatus.ACCEPTED if a.accepted else AssignmentStatus.DECLINED
    s.flush()
    finish(s, order, actor)
    return order


def still_open(s: Session, order: Order) -> set[str]:
    """Groups of a cancelled order with finished pieces, which must be received and closed."""
    return set(s.scalars(select(Member.group_id).join(Assignment).where(Assignment.order_id == order.id, Assignment.accepted > 0)))


def _end(s: Session, order: Order, actor: str) -> None:
    order.status, order.reserve = OrderStatus.CANCELLED, 0
    m = money(s, order)
    record(s, "order.ended", actor, {"order": order.id, "accepted": accepted(s, rounds(s, order)), "kept": m["kept"],
                                     "owed_back": m["owed_back"]})


def refund(s: Session, order: Order, amount: int, ref: str, day: date, actor: str) -> BuyerPayment:
    """Money the federation has paid back to the buyer. Paaludar moves nothing: it keeps the record."""
    from .disbursements import check_ref

    first = root(s, order)
    lock_order(s, first)
    if not actor.startswith(f"{first.federation_id}:"):
        raise WorkflowError("only the order's federation can record a refund")
    due = money(s, first)["owed_back"]
    if not 0 < amount <= due:
        raise WorkflowError(f"the refund due is Rs {format_inr(due)}")
    p = BuyerPayment(order_id=order.id, amount=-amount, ref=check_ref(s, order, ref), day=day, recorded_by=actor)
    s.add(p)
    record(s, "order.buyer_refund", actor, {"order": order.id, "amount": amount, "ref": p.ref, "day": day.isoformat()})
    s.flush()
    return p


def view(s: Session, order: Order) -> dict:
    """For the office's screen: this order among its rounds, and how it was cancelled."""
    fam = rounds(s, order)
    last = fam[-1]
    m = money(s, order)
    return {"round": number(s, order), "of": fam[0].id, "rounds": [{"id": o.id, "quantity": o.quantity, "due": o.due, "status": o.status} for o in fam],
            "missing": 0 if last.cancelled_at else outstanding(s, order), "can_open": last.id == order.id and last.status == OrderStatus.PARTIAL,
            "can_cancel": last.id == order.id and order.cancelled_at is None and order.status not in (OrderStatus.DELIVERED, OrderStatus.PAID),
            "cancelled": cancelled(order), "money": m}


def cancelled(order: Order) -> dict | None:
    if order.cancelled_at is None:
        return None
    return {"at": order.cancelled_at, "by": order.cancelled_by, "reason": order.cancel_reason, "kept": order.cancel_kept or 0,
            "settled": order.status == OrderStatus.CANCELLED}
