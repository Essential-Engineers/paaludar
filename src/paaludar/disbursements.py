"""Week 3, last step: paying each member her share once her group has approved the payout.

Release is its own step, never part of a vote: a payment error must not undo or delay a vote. The
federation holds the buyer's money, so one of its office bearers releases it. Each member is paid
to her UPI ID, or to her bank account if she has none. Account numbers are masked everywhere
outside the members table: events, API responses and logs.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Disbursement, DisbursementStatus, Group, Member, Order, Payout, PayoutLine, PayoutStatus
from .payers import Destination, Payer, Result, problem
from .services import WorkflowError, record


def destination(m: Member) -> Destination | None:
    if m.upi_id:
        return Destination("upi", upi_id=m.upi_id)
    if m.bank_account:
        return Destination("bank", account=m.bank_account, ifsc=m.bank_ifsc)
    return None


def set_account(s: Session, member: Member, actor: str, upi_id: str | None = None,
                bank_account: str | None = None, ifsc: str | None = None) -> Destination:
    """At onboarding, or to fix a failed payment. By the member or her leader. A UPI ID wins over a
    bank account, so giving one clears the other."""
    if actor not in (member.id, member.group.leader_id):
        raise WorkflowError("only the member or her group leader can change where she is paid")
    if bool(upi_id) == bool(bank_account):
        raise WorkflowError("give either a UPI ID or a bank account")
    d = Destination("upi", upi_id=upi_id.strip()) if upi_id else \
        Destination("bank", account=bank_account.strip(), ifsc=(ifsc or "").strip().upper())
    if reason := problem(d):
        raise WorkflowError(reason)
    member.upi_id, member.bank_account, member.bank_ifsc = d.upi_id, d.account, d.ifsc
    record(s, "member.payout_account", actor, {"member": member.id, "method": d.method, "to": d.masked})
    return d


def _payout(s: Session, order: Order, group_id: str) -> Payout:
    p = s.scalars(select(Payout).where(Payout.order_id == order.id, Payout.group_id == group_id)
                  .with_for_update()).first()  # two releases at once: the second waits
    if p is None:
        raise WorkflowError("payout not prepared")
    return p


def _check_actor(s: Session, p: Payout, actor: str) -> None:
    fed = s.get(Group, p.group_id).federation_id
    if not actor.startswith(f"{fed}:"):
        raise WorkflowError("only an office bearer of the group's federation can release its money")


def _live(line: PayoutLine) -> Disbursement | None:
    return next((d for d in line.disbursements if d.status != DisbursementStatus.FAILED), None)


def _send(s: Session, line: PayoutLine, actor: str, payer: Payer) -> Disbursement:
    attempt = len(line.disbursements) + 1
    key = f"paaludar-line{line.id}-try{attempt}"
    to = destination(s.get(Member, line.member_id))
    d = Disbursement(line=line, attempt=attempt, key=key, amount=line.share, method=to.method if to else "none",
                     to=to.masked if to else "-", provider=payer.name, released_by=actor)
    s.add(d)
    s.flush()  # the unique index refuses a second live attempt before anything is sent
    result = payer.send(key, line.share, to) if to else Result("failed", None, "no UPI ID or bank account on record")
    _apply(s, d, result, actor)
    return d


def _apply(s: Session, d: Disbursement, result: Result, actor: str) -> None:
    d.status, d.provider_ref, d.reason = DisbursementStatus(result.status), result.provider_ref, result.reason
    record(s, "payout.transfer", actor, {
        "payout": d.line.payout_id, "member": d.line.member_id, "amount": d.amount, "method": d.method,
        "to": d.to, "provider": d.provider, "ref": d.provider_ref, "key": d.key, "attempt": d.attempt,
        "status": d.status, "reason": d.reason,
    })


def _settle(s: Session, p: Payout, actor: str) -> None:
    due = [ln for ln in p.lines if ln.share > 0]
    if all((d := _live(ln)) and d.status == DisbursementStatus.PROCESSED for ln in due):
        p.status = PayoutStatus.PAID
        record(s, "payout.paid", actor, {"payout": p.id, "members": len(due), "total": sum(ln.share for ln in due)})
    s.flush()


def refresh(s: Session, p: Payout, actor: str, payer: Payer) -> None:
    """Ask the provider about transfers still processing."""
    for ln in p.lines:
        d = _live(ln)
        if d and d.status == DisbursementStatus.PROCESSING and d.provider_ref:
            result = payer.status(d.provider_ref)
            if result.status != d.status:
                _apply(s, d, result, actor)


def release(s: Session, order: Order, group_id: str, actor: str, payer: Payer) -> Payout:
    """Pay every member whose payment has not been tried. Safe to call again: anyone already paid
    or being paid is skipped, and a failed payment is tried again only through retry()."""
    p = _payout(s, order, group_id)
    _check_actor(s, p, actor)
    if p.status == PayoutStatus.PAID:
        raise WorkflowError("payout is already paid")
    if p.status != PayoutStatus.APPROVED:
        raise WorkflowError(f"payout is {p.status}; the group has not approved it")
    refresh(s, p, actor, payer)
    for ln in p.lines:
        if ln.share > 0 and _live(ln) is None and not ln.disbursements:
            _send(s, ln, actor, payer)
    _settle(s, p, actor)
    return p


def retry(s: Session, line: PayoutLine, actor: str, payer: Payer) -> Disbursement:
    """After a failed payment, usually once her account has been corrected. A new attempt, new key."""
    p = _payout(s, s.get(Order, line.payout.order_id), line.payout.group_id)
    _check_actor(s, p, actor)
    if p.status != PayoutStatus.APPROVED:
        raise WorkflowError(f"payout is {p.status}")
    if not line.disbursements:
        raise WorkflowError("release the payout first")
    if _live(line) is not None:
        raise WorkflowError("her payment has not failed")
    d = _send(s, line, actor, payer)
    _settle(s, p, actor)
    return d


def paid_view(line: PayoutLine) -> dict | None:
    """What a statement shows about her payment: the latest attempt, masked."""
    if not line.disbursements:
        return None
    d = line.disbursements[-1]
    return {"status": d.status, "method": d.method, "to": d.to, "attempt": d.attempt, "reason": d.reason}
