"""A member withdraws, or her details are put right, or a group gets another leader.

She can stop at any time, by telling her leader or the federation. From then on she gets no work and no
calls. What she is still owed is paid first; the moment nothing is owed, her name, phone number, account, PIN
and what she said on calls are removed. Her counts and pay stay in the record under her LokOS ID alone,
because the group's accounts depend on them.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import onboarding, production, services
from .models import (Assignment, AssignmentStatus, Call, CallJob, Group, JobStatus, Member, Order, Payout, PayoutLine,
                     PayoutStatus, Transfer, TransferStatus, User)
from .services import WorkflowError, record

GONE = ("leaving", "left")
NO_NAME = "Former member"


def _may(member: Member, actor: str) -> None:
    if actor != member.group.leader_id and not actor.startswith(f"{member.group.federation_id}:"):
        raise WorkflowError("only her group leader or the federation can do this for her")
    if member.status == "left":
        raise WorkflowError("she has left, and her details have been removed")


def owed(s: Session, member: Member) -> list[int]:
    """Orders she has work or pay in that is not settled yet."""
    paid = select(Payout.order_id).where(Payout.group_id == member.group_id, Payout.status == PayoutStatus.PAID)
    work = s.scalars(select(Assignment.order_id).join(Order).where(
        Assignment.member_id == member.id, Order.cancelled_at.is_(None), Assignment.status != AssignmentStatus.DECLINED,
        Assignment.accepted.is_(None) | (Assignment.accepted > 0), Assignment.order_id.not_in(paid)))
    pay = s.scalars(select(Payout.order_id).join(PayoutLine).where(
        PayoutLine.member_id == member.id, PayoutLine.share > 0, Payout.status != PayoutStatus.PAID))
    return sorted({*work, *pay})


def leave(s: Session, member: Member, actor: str, today: date) -> list[int]:
    """She asked to stop. Returns the orders that keep her details until she is paid for them."""
    _may(member, actor)
    if member.status == "leaving":
        raise WorkflowError("she has already asked to leave; her details go once she has been paid")
    if member.id == member.group.leader_id:
        raise WorkflowError("she leads the group; the federation has to choose another leader first")
    member.status = "leaving"
    record(s, "member.leaving", actor, {"member": member.id})
    s.flush()
    for t in s.scalars(select(Transfer).where(Transfer.to_member == member.id, Transfer.status == TransferStatus.PROPOSED)).all():
        production.respond_transfer(s, t, False, today)
    for a in s.scalars(select(Assignment).join(Order).where(Assignment.member_id == member.id, Order.cancelled_at.is_(None),
                                                            Assignment.status == AssignmentStatus.PROPOSED)).all():
        try:  # pieces she never said yes to go to the others; what she agreed to earlier stands
            services.respond(s, a, min(a.accepted or 0, a.proposed), today, actor)
        except WorkflowError:
            pass  # the group has delivered: its numbers are final
    for j in s.scalars(select(CallJob).where(CallJob.member_id == member.id, CallJob.status == JobStatus.PENDING)):
        j.status, j.note = JobStatus.SKIPPED, "she asked for no more calls"
    s.flush()
    left = owed(s, member)
    if not left:
        _erase(s, member)
    return left


def _erase(s: Session, member: Member) -> None:
    member.name, member.phone, member.status = NO_NAME, "", "left"
    member.upi_id = member.bank_account = member.bank_ifsc = None
    member.pending_upi_id = member.pending_bank_account = member.pending_bank_ifsc = member.pending_by = None
    member.pin_hash = member.pin_set_by = member.measured_rate = None
    member.trades, member.declared_rate = [], 0
    for c in s.scalars(select(Call).where(Call.member_id == member.id)):
        c.state, c.done, c.dialled = {}, True, None
    for u in s.scalars(select(User).where(User.member_id == member.id)):  # she led the group once
        u.name, u.phone, u.active, u.member_id = NO_NAME, f"removed-{u.id}", False, None
    record(s, "member.details_removed", "system", {"member": member.id})
    s.flush()


def sweep(s: Session, group: Group) -> int:
    """Remove the details of those who asked to leave and are now owed nothing."""
    ready = [m for m in group.members if m.status == "leaving" and not owed(s, m)]
    for m in ready:
        _erase(s, m)
    return len(ready)


def correct(s: Session, member: Member, actor: str, name: str, phone: str, language: str) -> list[str]:
    """Her details put right. The record says which changed, never what they were or are."""
    _may(member, actor)
    if language not in onboarding.LANGUAGES:
        raise WorkflowError("her call language must be Kannada or Hindi")
    new = {"name": onboarding._text(name, "member's name"), "language": language}
    if phone.strip():  # left empty: the number stays, which the screen shows only by its last digits
        new["phone"] = onboarding.phone_key(phone)
    changed = [k for k, v in new.items() if getattr(member, k) != v]
    for k in changed:
        setattr(member, k, new[k])
    if changed:
        record(s, "member.corrected", actor, {"member": member.id, "changed": sorted(changed)})
    return changed


def change_leader(s: Session, group: Group, member: Member | None, actor: str) -> str | None:
    """Another member leads the group from now on. Returns who led it before."""
    if not actor.startswith(f"{group.federation_id}:"):
        raise WorkflowError("only an office bearer of the group's federation can choose its leader")
    if member is None or member.group_id != group.id:
        raise WorkflowError("choose a member of this group")
    if member.id == group.leader_id:
        raise WorkflowError("she already leads the group")
    if member.status != "active":
        raise WorkflowError("she needs her PIN set before she can lead the group")
    was, group.leader_id = group.leader_id, member.id
    record(s, "group.leader_set", actor, {"group": group.id, "leader": member.id, "was": was})
    s.flush()
    return was
