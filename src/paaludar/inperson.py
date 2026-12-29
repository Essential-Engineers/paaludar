"""Answers a member gives face to face, on the phone her leader or the federation is signed in on: her pay
statement and vote, and an account change. For groups whose members are not called yet, or whom a call missed.

Her own PIN stands for her, as on a call, and the same lock after wrong tries applies. A call also proves
it is her phone; here nothing does, so the record says whose phone it was, the federation sees which votes
were given this way before it pays, and nobody can confirm an account change on the phone of the person who
asked for it. The PIN is asked again with the answer, so a statement left open can't be voted on by another."""

from sqlalchemy.orm import Session

from . import calls, disbursements, payouts
from .core import pin
from .core.payout import Vote
from .ivr import dialog
from .ivr.scripts import say
from .models import Member, Order, PayoutLine
from .services import WorkflowError

VIA = "in person:"


def _right_pin(s: Session, m: Member, digits: str) -> dict | None:
    """None when it is her PIN. Otherwise what to tell her; the miss is counted, so the caller must commit."""
    s.refresh(m, with_for_update=True)  # tries sent at once are counted one by one
    if not m.pin_hash:
        raise WorkflowError("she has no PIN yet; set one with her first")
    if payouts.pin_locked(m):
        raise WorkflowError("her PIN is locked after wrong tries; set a new one with her first")
    if pin.check(digits, m.pin_hash):
        return None
    payouts.pin_failed(s, m)
    return {"ok": False, "locked": payouts.pin_locked(m), "say": say(m.language, "pin_wrong")}


def _words(m: Member, *keys: str) -> dict:
    return {k: say(m.language, f"here_{k}") for k in keys}


def statement(s: Session, line: PayoutLine, digits: str, actor: str, vote: Vote | None = None) -> dict:
    """With her PIN: her own numbers, in her language. With her PIN and an answer: her vote."""
    m, o = s.get(Member, line.member_id), s.get(Order, line.payout.order_id)
    s.refresh(line.payout, with_for_update=True)
    if wrong := _right_pin(s, m, digits):
        return wrong
    via = VIA + actor
    if vote is not None:
        payouts.record_vote(s, line, vote, via=via)
        return {"ok": True, "voted": vote, "say": say(m.language, "vote_yes" if vote == Vote.APPROVE else "vote_no")}
    ctx = calls._context(s, "statement", m, o, o.due, line.id, m.language)
    payouts.mark_heard(s, line, via=via)
    return {"ok": True, "language": m.language, "statement": payouts.statement(line),
            "text": dialog.prepared_texts({"flow": "statement", "lang": m.language, "ctx": ctx})[0],
            "words": _words(m, "vote_ask", "vote_yes", "vote_no")}


def account(s: Session, m: Member, digits: str, actor: str, accept: bool | None = None) -> dict:
    """With her PIN: the account proposed for her, masked. With her PIN and an answer: her yes or no."""
    d = disbursements.pending(m)
    if d is None:
        raise WorkflowError("no account change is waiting for her")
    if m.pending_by == actor != m.id:
        other = "the federation's phone" if actor == m.group.leader_id else "her group leader's phone"
        raise WorkflowError(f"you entered this account, so she can't confirm it on your phone; she confirms it on {other}")
    if wrong := _right_pin(s, m, digits):
        return wrong
    if accept is not None:
        disbursements.confirm_account(s, m, accept, via=VIA + actor)
        return {"ok": True, "accepted": accept, "say": say(m.language, "account_yes" if accept else "account_no")}
    m.pin_failures = 0
    ctx = {"method": d.method} | calls._spoken(d)
    return {"ok": True, "language": m.language, "to": d.masked,
            "text": dialog.prepared_texts({"flow": "account", "lang": m.language, "ctx": ctx})[0],
            "words": _words(m, "account_ask", "account_yes", "account_no")}
