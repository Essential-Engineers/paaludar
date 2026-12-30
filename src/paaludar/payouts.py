"""Week 3, second step: each group's payout and each member's statement.

Built only from closed delivery numbers, so a statement never changes under a member who has heard
it. The money is split by core.payout; nothing here invents or rounds a number on its own.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import advances
from .core import payout as core
from .core import pin
from .core.money import format_inr
from .disbursements import buyer_paid, fund_view, paid_view, shared_with
from .models import BuyerDeduction, Delivery, Group, Handover, Member, Order, Payout, PayoutLine, PayoutStatus
from .services import WorkflowError, record


def _payout(s: Session, order: Order, group_id: str) -> Payout | None:
    return s.scalars(select(Payout).where(Payout.order_id == order.id, Payout.group_id == group_id)).first()


def prepare_payout(s: Session, order: Order, group_id: str, fund_bp: int, leader: str) -> Payout:
    """The leader prepares the group's payout once its delivery is closed. Material is charged for
    every piece handed in (rejects used material too), except pieces the material itself spoiled; overhead at the order's per-piece rate for
    the pieces the buyer accepted. Can be re-prepared until voting starts."""
    group = s.get(Group, group_id)
    if group is None:
        raise WorkflowError("unknown group")
    if group.leader_id != leader:
        raise WorkflowError("only the group's leader can prepare its payout")
    d = s.scalars(select(Delivery).where(Delivery.order_id == order.id, Delivery.group_id == group_id)).first()
    if d is None or not d.closed_by:
        raise WorkflowError("close the group's delivery first")
    p = _payout(s, order, group_id)
    if p is not None and p.status != PayoutStatus.DRAFT:
        raise WorkflowError(f"payout is {p.status}; it can no longer be changed")
    handovers = s.scalars(select(Handover).join(Member).where(Handover.order_id == order.id, Member.group_id == group_id)
                          .order_by(Handover.member_id)).all()
    work = [core.MemberWork(h.member_id, h.handed_in, h.paid or 0) for h in handovers]
    try:
        plan = core.plan_payout(
            received=d.accepted * order.price_per_piece - deducted(s, order, group_id),
            material=sum(h.handed_in - h.material_faults for h in handovers) * order.material_per_piece,
            overhead=order.overhead_total * d.accepted // order.quantity,
            group_fund_bp=fund_bp, work=work,
        )
    except ValueError as e:
        raise WorkflowError(str(e)) from e
    if p is None:
        p = Payout(order_id=order.id, group_id=group_id, prepared_by=leader, received=0, material=0, overhead=0,
                   fund_bp=0, group_fund=0, labour_pool=0)
        s.add(p)
    p.received, p.material, p.overhead = plan.received, plan.material, plan.overhead
    p.fund_bp, p.group_fund, p.labour_pool, p.prepared_by = fund_bp, plan.group_fund, plan.labour_pool, leader
    p.lines.clear()
    s.flush()  # delete old lines before inserting new ones (unique per member)
    p.lines = [PayoutLine(member_id=st.member_id, made=st.made, accepted=st.accepted, share=st.share)
               for st in plan.statements]
    record(s, "payout.prepared", leader, {
        "order": order.id, "group": group_id, "received": plan.received, "material": plan.material,
        "overhead": plan.overhead, "fund_bp": fund_bp, "group_fund": plan.group_fund,
        "labour_pool": plan.labour_pool, "shares": {st.member_id: st.share for st in plan.statements},
        "advance_repaid": advances.repaid(advances.get(s, order, group_id), plan.material),  # from material, not shares
    })
    s.flush()
    return p


def uncovered_costs(s: Session, order: Order, group_id: str) -> int:
    """How far the buyer's money for this group falls short of its material and other costs. 0: there is pay to share."""
    d = s.scalars(select(Delivery).where(Delivery.order_id == order.id, Delivery.group_id == group_id)).first()
    handed = s.scalar(select(func.coalesce(func.sum(Handover.handed_in - Handover.material_faults), 0)).join(Member).where(
        Handover.order_id == order.id, Member.group_id == group_id))
    costs = handed * order.material_per_piece + order.overhead_total * d.accepted // order.quantity
    return max(costs + deducted(s, order, group_id) - d.accepted * order.price_per_piece, 0)


def deducted(s: Session, order: Order, group_id: str) -> int:
    return sum(x.amount for x in deductions(s, order, group_id))


def deductions(s: Session, order: Order, group_id: str) -> list[BuyerDeduction]:
    return list(s.scalars(select(BuyerDeduction).where(BuyerDeduction.order_id == order.id,
                                                      BuyerDeduction.group_id == group_id).order_by(BuyerDeduction.id)))


def record_deduction(s: Session, order: Order, group_id: str, amount: int, reason: str, actor: str) -> Payout | None:
    """The buyer paid less for this group's pieces than they are worth (O-20). Its payout is worked
    out again from the lower amount and goes back to the members: every vote on the old numbers is
    dropped, so nobody is paid on numbers they didn't hear. Refused once release has started."""
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only an office bearer of the order's federation can record a deduction")
    d = s.scalars(select(Delivery).where(Delivery.order_id == order.id, Delivery.group_id == group_id)).first()
    if d is None:
        raise WorkflowError("the group hasn't delivered")
    if amount <= 0:
        raise WorkflowError("amount must be positive")
    if not (reason := reason.strip()):
        raise WorkflowError("say why the buyer deducted it")
    if deducted(s, order, group_id) + amount > d.accepted * order.price_per_piece:
        raise WorkflowError("deductions can't be more than the accepted pieces are worth")
    p = _payout(s, order, group_id)
    if p is not None and (p.disbursements or p.status == PayoutStatus.PAID):
        raise WorkflowError("the group's payout has been released; settle this with the group outside the app")
    s.add(BuyerDeduction(order_id=order.id, group_id=group_id, amount=amount, reason=reason, recorded_by=actor))
    record(s, "order.buyer_deduction", actor, {"order": order.id, "group": group_id, "amount": amount, "reason": reason})
    s.flush()
    if p is None:
        return None  # the leader's payout will start from the lower amount
    if uncovered_costs(s, order, group_id):
        raise WorkflowError("after that deduction the group's money would not cover its material; settle it with the buyer first")
    if p.status != PayoutStatus.DRAFT:
        record(s, "payout.reopened", actor, {"order": order.id, "group": group_id, "was": p.status,
                                             "votes_dropped": sum(1 for ln in p.lines if ln.vote)})
        p.status = PayoutStatus.DRAFT
    return prepare_payout(s, order, group_id, p.fund_bp, p.prepared_by)


PIN_LOCK_AFTER = 5  # wrong PINs in a row, across calls, before the leader has to reset it


def set_pin(s: Session, member: Member, new_pin: str, actor: str) -> None:
    """At onboarding, or by her leader or the federation after a lock. The PIN itself is never
    recorded. Whoever sets it could pass her PIN check, so an account change they proposed is
    dropped (and disbursements.set_account refuses their proposals while their PIN stands)."""
    if actor not in (member.id, member.group.leader_id) and not actor.startswith(f"{member.group.federation_id}:"):
        raise WorkflowError("only the member, her group leader or the federation can set her PIN")
    if member.status == "left":
        raise WorkflowError("she has left the group")
    try:
        member.pin_hash = pin.hash_pin(new_pin)
    except ValueError as e:
        raise WorkflowError(str(e)) from e
    member.pin_failures, member.pin_set_by = 0, actor
    record(s, "pin.set", actor, {"member": member.id})
    if member.status == "pending":  # she joined without a PIN; with one she can hear her statement and vote
        member.status = "active"
        record(s, "member.activated", actor, {"member": member.id})
    if actor != member.id and member.pending_by == actor:
        member.pending_upi_id = member.pending_bank_account = member.pending_bank_ifsc = member.pending_by = None
        record(s, "member.payout_account_dropped", actor, {"member": member.id, "reason": "proposer set her PIN"})


def pin_locked(member: Member) -> bool:
    return member.pin_failures >= PIN_LOCK_AFTER


def pin_failed(s: Session, member: Member) -> None:
    member.pin_failures += 1
    record(s, "pin.failed", member.id, {"member": member.id, "failures": member.pin_failures,
                                        "locked": pin_locked(member)})


def open_vote(s: Session, order: Order, group_id: str, leader: str) -> Payout:
    """Freeze the statements and start the statement calls."""
    p = _payout(s, order, group_id)
    if p is None:
        raise WorkflowError("payout not prepared")
    if s.get(Group, group_id).leader_id != leader:
        raise WorkflowError("only the group's leader can open the vote")
    if p.status != PayoutStatus.DRAFT:
        raise WorkflowError(f"payout is {p.status}")
    p.status = PayoutStatus.VOTING
    record(s, "payout.vote_opened", leader, {"order": order.id, "group": group_id, "members": len(p.lines)})
    return p


def _open_line(line: PayoutLine) -> Payout:
    p = line.payout
    if p.status != PayoutStatus.VOTING:
        raise WorkflowError(f"payout is {p.status}; voting is not open")
    return p


def mark_heard(s: Session, line: PayoutLine, via: str) -> None:
    _open_line(line)
    line.heard = True
    s.get(Member, line.member_id).pin_failures = 0
    record(s, "statement.heard", line.member_id, {"payout": line.payout_id, "via": via})


def tally(p: Payout) -> core.VoteResult:
    return core.tally([ln.member_id for ln in p.lines],
                      {ln.member_id: core.Vote(ln.vote) for ln in p.lines if ln.vote},
                      {ln.member_id for ln in p.lines if ln.heard})


def record_vote(s: Session, line: PayoutLine, vote: core.Vote, via: str) -> core.VoteResult:
    """Her own vote, after hearing her own statement. She may change it while voting is open."""
    p = _open_line(line)
    if not line.heard:
        raise WorkflowError("she has not heard her statement")
    previous, line.vote, line.voted_via = line.vote, vote, via
    record(s, "payout.vote", line.member_id, {"payout": p.id, "vote": vote, "replaces": previous, "via": via})
    return _settle(s, p)


def _settle(s: Session, p: Payout) -> core.VoteResult:
    s.flush()
    result = tally(p)
    if result.passed:
        p.status = PayoutStatus.APPROVED
        record(s, "payout.approved", "group", {"payout": p.id, "approvals": result.approvals,
                                               "eligible": result.eligible})
    return result


def resolve_dispute(s: Session, line: PayoutLine, leader: str, note: str) -> None:
    """The leader has talked to her and she agrees the numbers stand. Her vote is cleared so
    she can be called again. If the numbers were wrong, the payout has to be re-prepared."""
    _open_line(line)
    if s.get(Member, line.member_id).group.leader_id != leader:
        raise WorkflowError("only her group leader can resolve her dispute")
    if line.vote != core.Vote.DISPUTE:
        raise WorkflowError("no open dispute")
    line.vote = None
    record(s, "payout.dispute_resolved", leader, {"payout": line.payout_id, "member": line.member_id, "note": note})
    _settle(s, line.payout)


def statement(line: PayoutLine) -> dict:
    """What a member hears and sees. Per-piece rate is shown for her to check, never used to compute."""
    return {
        "member": line.member_id, "made": line.made, "paid_pieces": line.accepted,
        "not_paid": line.made - line.accepted, "share": line.share, "share_inr": format_inr(line.share),
        "per_piece_inr": format_inr(line.share // line.accepted) if line.accepted else None,
        "line": line.id, "heard": line.heard, "vote": line.vote,
        "in_person": bool(line.vote) and (line.voted_via or "").startswith("in person:"), "payment": paid_view(line),
    }


def payout_report(s: Session, order: Order, group_id: str) -> dict:
    p = _payout(s, order, group_id)
    if p is None:
        raise WorkflowError("payout not prepared")
    names = dict(s.execute(select(Member.id, Member.name).where(Member.group_id == group_id)).all())
    result = tally(p)
    return {
        "group": group_id, "status": p.status, "prepared_by": p.prepared_by,
        "received": p.received, "material": p.material, "overhead": p.overhead, "fund_bp": p.fund_bp,
        "group_fund": p.group_fund, "labour_pool": p.labour_pool,
        "inr": {k: format_inr(getattr(p, k)) for k in ("received", "material", "overhead", "group_fund", "labour_pool")},
        "group_fund_payment": fund_view(p), "buyer_paid_on_order": buyer_paid(s, order.id),
        "advance": advances.view(s, order, group_id)["advance"],
        "deductions": [{"amount_inr": format_inr(x.amount), "reason": x.reason} for x in deductions(s, order, group_id)],
        "statements": [statement(ln) | {"name": names.get(ln.member_id),
                                        "shared_with": [o.name for o in shared_with(s, s.get(Member, ln.member_id))]}
                       for ln in p.lines],
        "vote": {"approvals": result.approvals, "eligible": result.eligible, "disputes": result.disputes,
                 "passes": result.passed, "reason": result.reason},
    }
