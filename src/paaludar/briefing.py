"""From the buyer's sample to a leader who knows what is wanted.

For an order that began as a buyer's request, bulk work waits: the buyer approves a real sample, each
group gets a matching copy, and its leader confirms she has it and has understood the order sheet. An
order the federation typed in itself has no request, and nothing here holds it.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import BuyerRequest, Group, GroupBrief, Order, OrderStatus, SampleRound

BEFORE_WORK = (OrderStatus.SPLIT_APPROVED, OrderStatus.IN_PRODUCTION)


def _err(msg: str):
    from .services import WorkflowError
    return WorkflowError(msg)


def _record(s: Session, kind: str, actor: str, payload: dict) -> None:
    from .services import record
    record(s, kind, actor, payload)


def _text(raw: str | None, what: str, most: int = 500) -> str:
    v = " ".join((raw or "").split())
    if not v or len(v) > most:
        raise _err(f"write {what} (up to {most} characters)")
    return v


def request_of(s: Session, order: Order) -> BuyerRequest | None:
    return s.scalars(select(BuyerRequest).where(BuyerRequest.order_id == order.id)).first()


def sheet_of(req: BuyerRequest) -> dict:
    return next(o.sheet for o in reversed(req.offers) if o.agreed_at)


def buyers_request(s: Session, order: Order) -> BuyerRequest | None:
    """The request behind the order, or behind the order this is a later round of."""
    return request_of(s, s.get(Order, order.parent_id) if order.parent_id else order)


def allowed(s: Session, order: Order) -> int:
    """How many samples may be sent: the number in the terms, and any more the buyer has agreed to."""
    return sheet_of(request_of(s, order)).get("sample_rounds", 2) + order.extra_rounds


def ask_extra(s: Session, order: Order, text: str, actor: str) -> None:
    """The samples in the terms are used up. The buyer must agree before another is sent."""
    from .services import lock_order

    lock_order(s, order)
    past = rounds(s, order) if request_of(s, order) is not None else []
    if order.status != OrderStatus.SPLIT_APPROVED or not past or past[-1].approved is not False:
        raise _err("another sample is offered after the buyer has asked for changes")
    if len(past) < allowed(s, order):
        raise _err("the terms still allow another sample; send it")
    if order.extra_ask:
        raise _err("the buyer has not answered yet")
    order.extra_ask = _text(text, "what the buyer should know, such as who pays for it")
    _record(s, "sample.extra_asked", actor, {"order": order.id, "after": len(past)})


def agree_extra(s: Session, order: Order) -> None:
    from .services import lock_order

    lock_order(s, order)
    if order.status != OrderStatus.SPLIT_APPROVED or not order.extra_ask:
        raise _err("no extra sample is waiting for your answer")
    order.extra_ask, order.extra_rounds = None, order.extra_rounds + 1
    _record(s, "sample.extra_agreed", "buyer", {"order": order.id})


def rounds(s: Session, order: Order) -> list[SampleRound]:
    return list(s.scalars(select(SampleRound).where(SampleRound.order_id == order.id).order_by(SampleRound.round)))


def approved(s: Session, order: Order) -> SampleRound | None:
    return next((r for r in rounds(s, order) if r.approved), None)


def _brief(s: Session, order: Order, group_id: str) -> GroupBrief | None:
    return s.scalars(select(GroupBrief).where(GroupBrief.order_id == order.id, GroupBrief.group_id == group_id)).first()


def holds(s: Session, order: Order, group_id: str) -> str | None:
    """Why this group can't start yet, or None."""
    if request_of(s, order) is None:
        return None
    if approved(s, order) is None:
        return "the buyer has not approved the sample yet"
    b = _brief(s, order, group_id)
    if b is None or b.received_at is None:
        return "confirm that the group's copy of the sample has arrived first"
    if b.understood_at is None:
        return "read the order sheet and confirm you have understood it first"
    return None


def send_sample(s: Session, order: Order, photo: str, by_hand: bool, note: str | None, actor: str) -> SampleRound:
    from .services import lock_order

    lock_order(s, order)
    req = request_of(s, order)
    if req is None:
        raise _err("this order did not come from a buyer's request")
    if order.status != OrderStatus.SPLIT_APPROVED:
        raise _err("approve the split first: one of the chosen groups makes the sample")
    past = rounds(s, order)
    if past and past[-1].approved is None:
        raise _err("the buyer has not answered about the last sample")
    if past and past[-1].approved:
        raise _err("the buyer has already approved a sample")
    if len(past) >= (most := allowed(s, order)):
        raise _err(f"the terms allow {most} samples and they are used up; ask the buyer to agree to another first")
    r = SampleRound(order_id=order.id, round=len(past) + 1, photo=photo, by_hand=by_hand,
                    note=_text(note, "the note") if note and note.strip() else None, sent_by=actor)
    s.add(r)
    s.flush()
    _record(s, "sample.sent", actor, {"order": order.id, "round": r.round, "by_hand": by_hand})
    return r


def answer_sample(s: Session, order: Order, round_: int, ok: bool, change: str | None) -> SampleRound:
    """The buyer's answer, from their private page."""
    from .services import lock_order

    lock_order(s, order)
    past = rounds(s, order)
    r = past[-1] if past else None
    if r is None or r.round != round_:
        raise _err("a newer sample has been sent; reload the page")
    if r.approved is not None:
        raise _err("you have already answered about this sample")
    if order.cancelled_at is not None:
        raise _err("the order has been cancelled")
    r.approved, r.answered_at = ok, datetime.now(UTC)
    if ok:
        order.sample_photo = r.photo  # what every leader's photo check compares with
    else:
        r.answer = _text(change, "what should change")
    _record(s, "sample.approved" if ok else "sample.changes", "buyer", {"order": order.id, "round": r.round})
    return r


def send_copy(s: Session, order: Order, group_id: str, actor: str) -> GroupBrief:
    if order.cancelled_at is not None:
        raise _err("the order has been cancelled")
    if approved(s, order) is None:
        raise _err("copies are made only after the buyer approves the sample")
    if not any(gs.group_id == group_id and gs.proposed for gs in order.shares):
        raise _err("that group has no share in this order")
    b = _brief(s, order, group_id)
    if b is None:
        b = GroupBrief(order_id=order.id, group_id=group_id)
        s.add(b)
    if b.sent_at is None:
        b.sent_at = datetime.now(UTC)
        _record(s, "sample.copy_sent", actor, {"order": order.id, "group": group_id})
    s.flush()
    return b


def _hers(s: Session, order: Order, group_id: str, leader: str) -> GroupBrief:
    if s.get(Group, group_id).leader_id != leader:
        raise _err("only the group's leader can do this")
    b = _brief(s, order, group_id)
    if b is None or b.sent_at is None:
        raise _err("the federation has not sent the group's sample yet")
    return b


def received(s: Session, order: Order, group_id: str, leader: str) -> GroupBrief:
    b = _hers(s, order, group_id, leader)
    if b.received_at is None:
        b.received_at = datetime.now(UTC)
        _record(s, "sample.copy_received", leader, {"order": order.id, "group": group_id})
    return b


def understood(s: Session, order: Order, group_id: str, leader: str) -> GroupBrief:
    b = _hers(s, order, group_id, leader)
    if b.received_at is None:
        raise _err("confirm that the sample has arrived first")
    if b.question and not b.answer:
        raise _err("your question has not been answered yet")
    if b.understood_at is None:
        b.understood_at = datetime.now(UTC)
        _record(s, "order.understood", leader, {"order": order.id, "group": group_id})
    return b


def ask(s: Session, order: Order, group_id: str, leader: str, question: str) -> GroupBrief:
    b = _hers(s, order, group_id, leader)
    if b.understood_at is not None:
        raise _err("you have already confirmed; call the federation about anything new")
    b.question, b.answer = _text(question, "your question"), None
    _record(s, "order.question", leader, {"order": order.id, "group": group_id})
    return b


def reply(s: Session, order: Order, group_id: str, answer: str, actor: str) -> GroupBrief:
    b = _brief(s, order, group_id)
    if b is None or not b.question:
        raise _err("there is no question from this group")
    b.answer = _text(answer, "an answer")
    _record(s, "order.answered", actor, {"order": order.id, "group": group_id})
    return b


def view(s: Session, order: Order, group_id: str | None = None) -> dict:
    """The order sheet and samples, for the federation (every group) or one leader (hers). An order the
    federation typed in has the details it was saved with, and no steps to wait for."""
    req = request_of(s, order)
    if req is None and order.parent_id and (first := buyers_request(s, order)) is not None:
        # A later round: the same sheet for fewer pieces and a new date. The sample is approved already.
        keep = ("details", "must", "reject")
        sheet = {k: v for k, v in sheet_of(first).items() if k in keep}
        return {"request": None, "sheet": {"product": order.product, "quantity": order.quantity, "due": order.due.isoformat()} | sheet,
                "sample_by": None, "photos": len(first.photos or []), "groups": [], "rounds": [], "allowed": 0, "extra_ask": None}
    if req is None:
        details = {k: ", ".join(map(str, v)) if isinstance(v, list) else str(v) for k, v in (order.spec or {}).items()}
        return {"request": None, "sheet": {"product": order.product, "quantity": order.quantity, "due": order.due.isoformat(),
                                           "details": details, "must": [], "reject": []},
                "sample_by": None, "photos": 0, "groups": [], "rounds": [], "allowed": 0, "extra_ask": None}
    briefs = {b.group_id: b for b in s.scalars(select(GroupBrief).where(GroupBrief.order_id == order.id))}
    groups = []
    for gs in order.shares:
        if not gs.proposed or group_id not in (None, gs.group_id):
            continue
        b = briefs.get(gs.group_id)
        groups.append({"id": gs.group_id, "name": s.get(Group, gs.group_id).name, "holds": holds(s, order, gs.group_id)}
                      | {k: getattr(b, k, None) for k in ("sent_at", "received_at", "understood_at", "question", "answer")})
    sheet = sheet_of(req)
    if group_id is not None:  # what the buyer pays is between them and the federation
        sheet = {k: v for k, v in sheet.items() if k in ("product", "quantity", "due", "details", "must", "reject")}
    return {"request": req.id, "sheet": sheet, "sample_by": req.sample, "photos": len(req.photos or []), "groups": groups,
            "allowed": allowed(s, order), "extra_ask": order.extra_ask,
            "rounds": [{"round": r.round, "by_hand": r.by_hand, "note": r.note, "sent_at": r.sent_at,
                        "approved": r.approved, "answer": r.answer} for r in rounds(s, order)]}


def copy_sent(s: Session, order: Order, group_id: str) -> bool:
    b = _brief(s, order, group_id)
    return b is not None and b.sent_at is not None
