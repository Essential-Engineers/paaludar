"""Week 3, second step: each group's payout and each member's statement.

Built only from closed delivery numbers, so a statement never changes under a member who has heard
it. The money is split by core.payout; nothing here invents or rounds a number on its own.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import payout as core
from .core.money import format_inr
from .models import Delivery, Group, Handover, Member, Order, Payout, PayoutLine, PayoutStatus
from .services import WorkflowError, record


def _payout(s: Session, order: Order, group_id: str) -> Payout | None:
    return s.scalars(select(Payout).where(Payout.order_id == order.id, Payout.group_id == group_id)).first()


def prepare_payout(s: Session, order: Order, group_id: str, fund_bp: int, leader: str) -> Payout:
    """The leader prepares the group's payout once its delivery is closed. Material is charged for
    every piece handed in (rejects used material too); overhead at the order's per-piece rate for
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
            received=d.accepted * order.price_per_piece,
            material=sum(h.handed_in for h in handovers) * order.material_per_piece,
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
    })
    s.flush()
    return p


def statement(line: PayoutLine) -> dict:
    """What a member hears and sees. Per-piece rate is shown for her to check, never used to compute."""
    return {
        "member": line.member_id, "made": line.made, "paid_pieces": line.accepted,
        "not_paid": line.made - line.accepted, "share": line.share, "share_inr": format_inr(line.share),
        "per_piece_inr": format_inr(line.share // line.accepted) if line.accepted else None,
    }


def payout_report(s: Session, order: Order, group_id: str) -> dict:
    p = _payout(s, order, group_id)
    if p is None:
        raise WorkflowError("payout not prepared")
    names = dict(s.execute(select(Member.id, Member.name).where(Member.group_id == group_id)).all())
    return {
        "group": group_id, "status": p.status, "prepared_by": p.prepared_by,
        "received": p.received, "material": p.material, "overhead": p.overhead, "fund_bp": p.fund_bp,
        "group_fund": p.group_fund, "labour_pool": p.labour_pool,
        "inr": {k: format_inr(getattr(p, k)) for k in ("received", "material", "overhead", "group_fund", "labour_pool")},
        "statements": [statement(ln) | {"name": names.get(ln.member_id)} for ln in p.lines],
    }
