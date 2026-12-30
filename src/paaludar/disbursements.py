"""Week 3, last step: paying each member her share once her group has approved the payout.

The buyer pays the federation, so the federation holds the group's money and one of its office
bearers releases it, only on the group's vote and only against the buyer's recorded payment. Each
member is paid to her UPI ID, or to her bank account if she has none; the group fund goes to the
group's own bank account. Release is its own step, never part of a vote: a payment error must not
undo or delay a vote. Account numbers are masked everywhere outside the members and groups tables:
events, API responses and logs.
"""

import re
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .core.money import format_inr
from .models import (BuyerPayment, Disbursement, DisbursementStatus, Event, Group, Member, Order, Payout,
                     PayoutLine, PayoutStatus)
from .payers import Destination, ManualPayer, Payer, Result, problem
from .services import WorkflowError, record
from .vault import tag

BY_HAND = ManualPayer.name
REF = re.compile(r"^[A-Z0-9]{8,35}$")


def destination(m: Member | Group) -> Destination | None:
    if getattr(m, "upi_id", None):
        return Destination("upi", upi_id=m.upi_id)
    if m.bank_account:
        return Destination("bank", account=m.bank_account, ifsc=m.bank_ifsc)
    return None


def _destination(upi_id: str | None, bank_account: str | None, ifsc: str | None) -> Destination:
    if bool(upi_id) == bool(bank_account):
        raise WorkflowError("give either a UPI ID or a bank account")
    d = Destination("upi", upi_id=upi_id.strip()) if upi_id else \
        Destination("bank", account=bank_account.strip(), ifsc=(ifsc or "").strip().upper())
    if reason := problem(d):
        raise WorkflowError(reason)
    return d


def _store(member: Member, d: Destination) -> None:
    member.upi_id, member.bank_account, member.bank_ifsc = d.upi_id, d.account, d.ifsc
    member.pending_upi_id = member.pending_bank_account = member.pending_bank_ifsc = member.pending_by = None


def pending(member: Member) -> Destination | None:
    if member.pending_upi_id:
        return Destination("upi", upi_id=member.pending_upi_id)
    if member.pending_bank_account:
        return Destination("bank", account=member.pending_bank_account, ifsc=member.pending_bank_ifsc)
    return None


def set_account(s: Session, member: Member, actor: str, upi_id: str | None = None,
                bank_account: str | None = None, ifsc: str | None = None) -> tuple[Destination, bool]:
    """Her first account (at onboarding, by her or her leader) takes effect at once. A UPI ID wins
    over a bank account, so giving one clears the other. Replacing an existing account only proposes
    it, whoever asks: the actor here is not proven, and her PIN on a call is the only proof she has.
    Nothing is paid there until she confirms it on that call (confirm_account). Returns the
    destination and whether it is still pending."""
    if actor not in (member.id, member.group.leader_id) and not actor.startswith(f"{member.group.federation_id}:"):
        raise WorkflowError("only the member, her group leader or the federation can change where she is paid")
    if member.status == "left":
        raise WorkflowError("she has left the group")
    if actor != member.id and member.pin_set_by == actor:
        other = "the federation" if actor == member.group.leader_id else "her group leader"
        raise WorkflowError(f"you set her current PIN, so you can't also change her account; ask {other} to enter it")
    d = _destination(upi_id, bank_account, ifsc)
    if destination(member) is not None:
        member.pending_upi_id, member.pending_bank_account, member.pending_bank_ifsc = d.upi_id, d.account, d.ifsc
        member.pending_by = actor
        record(s, "member.payout_account_proposed", actor, {"member": member.id, "method": d.method, "to": d.masked})
        _flag(s, member, d, actor)
        return d, True
    _store(member, d)
    record(s, "member.payout_account", actor, {"member": member.id, "method": d.method, "to": d.masked})
    _flag(s, member, d, actor)
    return d, False


def _flag(s: Session, member: Member, d: Destination, actor: str) -> None:
    if others := shared_with(s, member, d):
        record(s, "account.shared_flagged", actor, {"member": member.id, "with": [o.id for o in others], "to": d.masked})


def confirm_account(s: Session, member: Member, accept: bool, via: str) -> Destination:
    """She heard the proposed account after her PIN and said yes or no."""
    d = pending(member)
    if d is None:
        raise WorkflowError("no account change is waiting for her")
    by = member.pending_by
    if accept:
        _store(member, d)
        record(s, "member.payout_account", member.id,
               {"member": member.id, "method": d.method, "to": d.masked, "proposed_by": by, "via": via})
    else:
        member.pending_upi_id = member.pending_bank_account = member.pending_bank_ifsc = member.pending_by = None
        record(s, "member.payout_account_refused", member.id,
               {"member": member.id, "method": d.method, "to": d.masked, "proposed_by": by, "via": via})
    return d


def set_group_account(s: Session, group: Group, actor: str, bank_account: str, ifsc: str) -> Destination:
    """Where the group fund goes. Set by the federation, which opened the order with the group."""
    if not actor.startswith(f"{group.federation_id}:"):
        raise WorkflowError("only an office bearer of the group's federation can set the group's account")
    d = _destination(None, bank_account, ifsc)
    group.bank_account, group.bank_ifsc = d.account, d.ifsc
    record(s, "group.payout_account", actor, {"group": group.id, "to": d.masked})
    return d


def check_ref(s: Session, order: Order, ref: str) -> str:
    """The same bank reference twice is one payment, in whichever round it was recorded."""
    if not (ref := ref.strip()):
        raise WorkflowError("give the bank reference (UTR or cheque number)")
    if s.scalars(select(BuyerPayment).where(BuyerPayment.order_id.in_(_rounds(s, order.id)), BuyerPayment.ref == ref)).first():
        raise WorkflowError(f"payment {ref} is already recorded")
    return ref


def _rounds(s: Session, order_id: int) -> list[int]:
    from .family import ids
    return ids(s, order_id)


def record_buyer_payment(s: Session, order: Order, actor: str, amount: int, ref: str, day: date) -> BuyerPayment:
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only an office bearer of the order's federation can record the buyer's payment")
    if amount <= 0:
        raise WorkflowError("amount must be positive")
    ref = check_ref(s, order, ref)
    bp = BuyerPayment(order_id=order.id, amount=amount, ref=ref, day=day, recorded_by=actor)
    s.add(bp)
    record(s, "order.buyer_payment", actor, {"order": order.id, "amount": amount, "ref": ref, "day": day.isoformat()})
    s.flush()
    return bp


def buyer_paid(s: Session, order_id: int) -> int:
    return s.scalar(select(func.coalesce(func.sum(BuyerPayment.amount), 0)).where(
        BuyerPayment.order_id.in_(_rounds(s, order_id))))


def released_except(s: Session, order_id: int, but: Payout) -> int:
    """What the buyer's money already covers: payouts of this order, in any round, that have been released."""
    return s.scalar(select(func.coalesce(func.sum(Payout.received), 0)).where(
        Payout.order_id.in_(_rounds(s, order_id)), Payout.id != but.id, Payout.disbursements.any()))


def _check_funds(s: Session, order: Order, p: Payout) -> None:
    """This group's money (its accepted pieces x price) must already be in from the buyer, after
    the groups released before it."""
    need = released_except(s, order.id, p) + p.received
    paid = buyer_paid(s, order.id)
    if paid < need:
        raise WorkflowError(f"the buyer has paid Rs {format_inr(paid)} of Rs {format_inr(need)} needed; "
                            f"Rs {format_inr(need - paid)} short")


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


def _live(attempts: list[Disbursement]) -> Disbursement | None:
    return next((d for d in attempts if d.status != DisbursementStatus.FAILED), None)


def _fund_attempts(p: Payout) -> list[Disbursement]:
    return [d for d in p.disbursements if d.line_id is None]


def _send(s: Session, p: Payout, line: PayoutLine | None, actor: str, payer: Payer) -> Disbursement:
    """One attempt: to her account for a line, to the group's account for the group fund (no line)."""
    if line is None:
        attempt = len(_fund_attempts(p)) + 1
        key, amount, to = f"paaludar-fund{p.id}-try{attempt}", p.group_fund, destination(s.get(Group, p.group_id))
    else:
        attempt = len(line.disbursements) + 1
        key, amount, to = f"paaludar-line{line.id}-try{attempt}", line.share, destination(s.get(Member, line.member_id))
    d = Disbursement(payout=p, line=line, attempt=attempt, key=key, amount=amount, method=to.method if to else "none",
                     to=to.masked if to else "-", provider=payer.name, released_by=actor)
    s.add(d)
    s.flush()  # the unique index refuses a second live attempt before anything is sent
    why = held(s, s.get(Member, line.member_id)) if line is not None and to else None
    if why:
        result = Result("failed", None, why)
    elif to or (line is not None and payer.name == BY_HAND):  # by hand, a member without an account is paid in cash
        result = payer.send(key, amount, to)
    else:
        result = Result("failed", None, "no UPI ID or bank account on record")
    _apply(s, d, result, actor)
    return d


def _apply(s: Session, d: Disbursement, result: Result, actor: str, **more) -> None:
    d.status, d.provider_ref, d.reason = DisbursementStatus(result.status), result.provider_ref, result.reason
    record(s, "payout.transfer", actor, {
        "payout": d.payout_id, "member": d.line.member_id if d.line else None, "group_fund": d.line is None,
        "amount": d.amount, "method": d.method, "to": d.to, "provider": d.provider, "ref": d.provider_ref,
        "key": d.key, "attempt": d.attempt, "status": d.status, "reason": d.reason,
    } | more)


def _due(p: Payout) -> list[list[Disbursement]]:
    """Attempts for everything this payout must pay: each member with a share, and the group fund."""
    return [ln.disbursements for ln in p.lines if ln.share > 0] + ([_fund_attempts(p)] if p.group_fund > 0 else [])


def _settle(s: Session, p: Payout, actor: str) -> None:
    if all((d := _live(a)) and d.status == DisbursementStatus.PROCESSED for a in _due(p)):
        p.status = PayoutStatus.PAID
        due = [ln for ln in p.lines if ln.share > 0]
        record(s, "payout.paid", actor, {"payout": p.id, "members": len(due), "total": sum(ln.share for ln in due),
                                         "group_fund": p.group_fund})
        s.flush()
        from . import leaving
        leaving.sweep(s, s.get(Group, p.group_id))
    s.flush()


# ---- paying by hand: the federation pays from its own bank or UPI app and records it here ----

def _by_hand(s: Session, d: Disbursement, actor: str) -> Payout:
    s.refresh(s.get(Order, d.payout.order_id), with_for_update=True)  # as release(): one change at a time
    s.refresh(d)
    _check_actor(s, d.payout, actor)
    if d.provider != BY_HAND:
        raise WorkflowError("this payment was not made by hand")
    return d.payout


def _whose(s: Session, d: Disbursement) -> str:
    return s.get(Member, d.line.member_id).name if d.line else "the group fund"


def pay_to(s: Session, d: Disbursement, actor: str) -> dict:
    """The full account, for the person about to pay it. Shown one at a time, and each look is recorded."""
    p = _by_hand(s, d, actor)
    if d.status != DisbursementStatus.PROCESSING:
        raise WorkflowError(f"this payment is {'already recorded as paid' if d.status == DisbursementStatus.PROCESSED else 'not waiting'}")
    to = destination(s.get(Member, d.line.member_id) if d.line else s.get(Group, p.group_id))
    if (to.masked if to else "-") != d.to:
        raise WorkflowError("her account has changed since the pay was released; record this one as not paid, then try again")
    if to:
        record(s, "account.viewed", actor, {"payout": p.id, "member": d.line.member_id if d.line else None, "to": d.to})
    return {"id": d.id, "name": _whose(s, d), "amount": d.amount, "amount_inr": format_inr(d.amount),
            "method": d.method, "upi_id": to.upi_id if to else None, "account": to.account if to else None,
            "ifsc": to.ifsc if to else None}


def record_paid(s: Session, d: Disbursement, actor: str, how: str, ref: str | None, day: date, today: date,
                her_pin: str | None = None) -> dict:
    """She was paid. A transfer needs its bank reference; cash leaves no trace at a bank, so it needs her PIN."""
    p = _by_hand(s, d, actor)
    if d.status == DisbursementStatus.PROCESSED:
        raise WorkflowError("this payment is already recorded")
    if d.status != DisbursementStatus.PROCESSING:
        raise WorkflowError("this payment was recorded as not paid; try paying again first")
    if day > today:
        raise WorkflowError("the payment date can't be in the future")
    if how == "cash":
        if d.line is None:
            raise WorkflowError("the group fund goes to the group's bank account, not in cash")
        from .inperson import _right_pin
        if wrong := _right_pin(s, s.get(Member, d.line.member_id), her_pin or ""):
            return wrong
        ref, d.to = "cash", "cash"
    else:
        if d.method == "none":
            raise WorkflowError("she has no UPI ID or bank account here; pay her in cash, or add her account and try again")
        ref = re.sub(r"[\s-]", "", ref or "").upper()
        if not REF.match(ref) or not re.search(r"\d", ref):
            raise WorkflowError("enter the bank reference (UTR) from the payment: 8 to 35 letters and numbers")
        used = s.scalars(select(Disbursement).where(Disbursement.provider == BY_HAND, Disbursement.provider_ref == ref,
                                                    Disbursement.status == DisbursementStatus.PROCESSED)).first()
        if used:
            raise WorkflowError(f"that reference is already recorded for {_whose(s, used)}; each payment has its own")
    d.method = how
    _apply(s, d, Result("processed", ref), actor, paid_on=day.isoformat())
    _settle(s, p, actor)
    return {"ok": True}


def record_unpaid(s: Session, d: Disbursement, actor: str, reason: str) -> None:
    """It could not be made, or it came back from her bank. Then the pay is open again, to be tried once more."""
    p = _by_hand(s, d, actor)
    if d.status == DisbursementStatus.FAILED:
        raise WorkflowError("this payment is already recorded as not paid")
    if not (reason := reason.strip()):
        raise WorkflowError("say why it was not paid")
    if d.status == DisbursementStatus.PROCESSED:
        if d.method == "cash":
            raise WorkflowError("she confirmed this cash with her PIN; settle it with her outside the app")
        if d.line and s.get(Member, d.line.member_id).status == "left":
            raise WorkflowError("she has left and her account has been removed; settle it with her outside the app")
        reason = f"came back: {reason}"
    _apply(s, d, Result("failed", d.provider_ref, reason), actor)
    if p.status == PayoutStatus.PAID:
        p.status = PayoutStatus.APPROVED
    s.flush()


def to_pay(p: Payout) -> list[Disbursement]:
    """What the federation still has to pay by hand."""
    return [d for a in _due(p) if (d := _live(a)) and d.provider == BY_HAND and d.status == DisbursementStatus.PROCESSING]


def refresh(s: Session, p: Payout, actor: str, payer: Payer) -> None:
    """Ask the provider about transfers still processing."""
    for attempts in _due(p):
        d = _live(attempts)
        if d and d.status == DisbursementStatus.PROCESSING and d.provider_ref:
            result = payer.status(d.provider_ref)
            if result.status != d.status:
                _apply(s, d, result, actor)


def release(s: Session, order: Order, group_id: str, actor: str, payer: Payer) -> Payout:
    """Pay every member whose payment has not been tried, and the group fund. Safe to call again:
    anything already paid or being paid is skipped, and a failed payment is tried again only
    through retry()."""
    s.refresh(order, with_for_update=True)  # two groups of one order released at once: one check at a time
    p = _payout(s, order, group_id)
    _check_actor(s, p, actor)
    if p.status == PayoutStatus.PAID:
        raise WorkflowError("payout is already paid")
    if p.status != PayoutStatus.APPROVED:
        raise WorkflowError(f"payout is {p.status}; the group has not approved it")
    if not p.disbursements:
        _check_funds(s, order, p)
    refresh(s, p, actor, payer)
    for ln in p.lines:
        if ln.share > 0 and not ln.disbursements:
            _send(s, p, ln, actor, payer)
    if p.group_fund > 0 and not _fund_attempts(p):
        _send(s, p, None, actor, payer)
    _settle(s, p, actor)
    return p


# ---- one account behind two members (X-10) ----
# Matched loosely on purpose: a false match costs the federation one click, a miss lets a leader
# collect several shares. UPI IDs ignore case and spaces; a bank account matches on the bank (the
# first four letters of the IFSC) and the number, so another branch's code doesn't hide it. A UPI
# alias of the same bank account (name@ybl and phone@paytm) can't be seen without a provider lookup.
# The accounts are encrypted, so the match is on their keyed fingerprint (vault.tag).

def shared_with(s: Session, member: Member, d: Destination | None = None) -> list[Member]:
    """Other members whose confirmed account is the same as hers (or as `d`, a proposal)."""
    d = d or destination(member)
    if d is None:
        return []
    return list(s.scalars(select(Member).where(
        Member.account_tag == tag(d.upi_id, d.account, d.ifsc), Member.id != member.id).order_by(Member.id)))


def _allowance(member: Member, others: list[Member]) -> dict:
    """What the federation clears: exactly these members on this (masked) account. Anyone joining,
    or any account changing, needs clearing again. Never the account itself, nor a hash of it."""
    d = destination(member)
    to = Destination("upi", upi_id=d.upi_id.strip().lower()) if d.method == "upi" else \
        Destination("bank", account=d.account.strip(), ifsc=(d.ifsc or "")[:4].upper())  # matched as vault.tag does
    return {"members": sorted([member.id] + [o.id for o in others]), "to": to.masked}


def _allowed(s: Session, member: Member, others: list[Member]) -> bool:
    key = _allowance(member, others)
    return any({"members": p["members"], "to": p["to"]} == key
               for p in s.scalars(select(Event.payload).where(Event.kind == "account.shared_allowed")))


def held(s: Session, member: Member) -> str | None:
    """Why a payment to her must wait, if her account is also another member's and isn't cleared."""
    others = shared_with(s, member)
    if not others or _allowed(s, member, others):
        return None
    return (f"same account as {', '.join(f'{o.name} ({o.id})' for o in others)}; "
            f"held until the federation checks it")


def shared_view(s: Session, member: Member) -> dict:
    others, d = shared_with(s, member), pending(member)
    return {"shared_with": [o.name for o in others], "shared_allowed": bool(others) and _allowed(s, member, others),
            "proposed_shared_with": [o.name for o in shared_with(s, member, d)] if d else []}


def allow_shared(s: Session, member: Member, actor: str, note: str) -> dict:
    """The federation checked (a household account, say) and lets these members be paid there."""
    if not actor.startswith(f"{member.group.federation_id}:"):
        raise WorkflowError("only the federation can clear a shared account")
    if not note.strip():
        raise WorkflowError("say what you checked")
    others = shared_with(s, member)
    if not others:
        raise WorkflowError("her account isn't shared with another member")
    key = _allowance(member, others)
    record(s, "account.shared_allowed", actor, key | {"note": note.strip()})
    return key


def _retryable(p: Payout, actor: str, s: Session, attempts: list[Disbursement]) -> None:
    _check_actor(s, p, actor)
    if p.status != PayoutStatus.APPROVED:
        raise WorkflowError(f"payout is {p.status}")
    if not attempts:
        raise WorkflowError("release the payout first")
    if _live(attempts) is not None:
        raise WorkflowError("this payment has not failed")


def retry(s: Session, line: PayoutLine, actor: str, payer: Payer) -> Disbursement:
    """After a failed payment, usually once her account has been corrected. A new attempt, new key.
    Paid only to her confirmed account, never to one still waiting for her confirmation."""
    p = _payout(s, s.get(Order, line.payout.order_id), line.payout.group_id)
    _retryable(p, actor, s, line.disbursements)
    if why := held(s, s.get(Member, line.member_id)):
        raise WorkflowError(why)  # no new failed attempt until the federation has looked
    d = _send(s, p, line, actor, payer)
    _settle(s, p, actor)
    return d


def retry_fund(s: Session, order: Order, group_id: str, actor: str, payer: Payer) -> Disbursement:
    p = _payout(s, order, group_id)
    _retryable(p, actor, s, _fund_attempts(p))
    d = _send(s, p, None, actor, payer)
    _settle(s, p, actor)
    return d


def _view(attempts: list[Disbursement]) -> dict | None:
    if not attempts:
        return None
    d = attempts[-1]
    return {"id": d.id, "status": d.status, "method": d.method, "to": d.to, "attempt": d.attempt, "reason": d.reason,
            "by_hand": d.provider == BY_HAND, "ref": d.provider_ref if d.provider == BY_HAND else None}


def paid_view(line: PayoutLine) -> dict | None:
    """What a statement shows about her payment: the latest attempt, masked."""
    return _view(line.disbursements)


def fund_view(p: Payout) -> dict | None:
    return _view(_fund_attempts(p))
