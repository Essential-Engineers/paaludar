"""Week 2 workflow: daily check-ins, absences, moving work, photo quality checks."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import fulfilment, moves, workload
from .core import progress
from .models import (
    Absence,
    Assignment,
    AssignmentStatus,
    CheckIn,
    Handover,
    Member,
    Order,
    OrderStatus,
    QualityCheck,
    QualityDecision,
    Transfer,
    TransferStatus,
)
from .services import PACKING_DAYS, WorkflowError, going, lock_order, member_owed, member_rate, record


def last_work_day(order: Order) -> date:
    return order.due - timedelta(days=PACKING_DAYS + 1)


def _assignment(s: Session, order_id: int, member_id: str) -> Assignment:
    a = s.scalars(select(Assignment).where(Assignment.order_id == order_id, Assignment.member_id == member_id)).first()
    if a is None or not a.accepted:
        raise WorkflowError("member has no accepted pieces in this order")
    return a


def _made(s: Session, order_id: int, member_id: str, before: date | None = None) -> int:
    q = select(func.coalesce(func.sum(CheckIn.made), 0)).where(CheckIn.order_id == order_id, CheckIn.member_id == member_id)
    if before is not None:
        q = q.where(CheckIn.day < before)
    return int(s.scalar(q))


# ---- check-ins ----

def record_checkin(s: Session, order: Order, member_id: str, day: date, made: int, channel: str = "ivr") -> CheckIn:
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    going(order)
    if made < 0:
        raise WorkflowError("count cannot be negative")
    if not order.started_on <= day <= last_work_day(order):
        raise WorkflowError("day is outside the production window")
    a = _assignment(s, order.id, member_id)
    row = s.scalars(select(CheckIn).where(CheckIn.order_id == order.id, CheckIn.member_id == member_id, CheckIn.day == day)).first()
    previous = None if row is None else row.made
    left = a.accepted - (_made(s, order.id, member_id) - (previous or 0))
    if made > left:
        raise WorkflowError(f"she has only {left} of her {a.accepted} pieces left to make")
    if row is None:
        row = CheckIn(order_id=order.id, member_id=member_id, day=day, made=made, channel=channel)
        s.add(row)
    else:
        row.made, row.channel = made, channel
    record(s, "checkin", member_id, {"order": order.id, "day": day.isoformat(), "made": made,
                                     "replaces": previous, "channel": channel})
    s.flush()
    return row


def record_absence(s: Session, order: Order, member_id: str, start: date, days: int, reason: str,
                   actor: str | None = None) -> Absence:
    """By her own call, or by her leader when she told the leader in person."""
    _assignment(s, order.id, member_id)
    if actor not in (None, member_id) and actor != s.get(Member, member_id).group.leader_id:
        raise WorkflowError("only the member or her group leader can record her absence")
    if not 1 <= days <= 30:
        raise WorkflowError("an absence is 1 to 30 days")
    row = Absence(order_id=order.id, member_id=member_id, start=start, days=days, reason=reason)
    s.add(row)
    record(s, "absence", actor or member_id, {"order": order.id, "member": member_id, "start": start.isoformat(),
                                               "days": days, "reason": reason})
    s.flush()
    return row


def _days_out(absences: list[Absence], after: date, until: date) -> int:
    """Working days in (after, until] covered by any reported absence."""
    out = set()
    for a in absences:
        for i in range(a.days):
            d = a.start + timedelta(days=i)
            if after < d <= until:
                out.add(d)
    return len(out)


def member_progress(s: Session, order: Order, today: date) -> dict[str, list[tuple[Member, progress.MemberProgress]]]:
    """Per group: each accepted member's progress up to and including today."""
    rows = s.execute(
        select(Assignment, Member).join(Member).where(Assignment.order_id == order.id, Assignment.accepted > 0)
        .order_by(Member.group_id, Member.id)
    ).all()
    end = last_work_day(order)
    handed = handed_in(s, order)
    out: dict[str, list] = {}
    for a, m in rows:
        checkins = s.scalars(select(CheckIn).where(CheckIn.order_id == order.id, CheckIn.member_id == m.id, CheckIn.day <= today)).all()
        absences = s.scalars(select(Absence).where(Absence.order_id == order.id, Absence.member_id == m.id)).all()
        p = progress.MemberProgress(
            member_id=m.id, committed=a.accepted, made=handed.get(m.id, sum(c.made for c in checkins)),
            days_reported=len(checkins), prior_rate=member_rate(m), days_out=_days_out(absences, today, end),
        )
        out.setdefault(m.group_id, []).append((m, p))
    return out


def handed_in(s: Session, order: Order) -> dict[str, int]:
    """Members who have handed their pieces to the leader. Her work on this order is done: she made
    what she handed in, is short of nothing, and her pieces don't move."""
    return {h.member_id: h.handed_in for h in s.scalars(select(Handover).where(Handover.order_id == order.id))}


def progress_report(s: Session, order: Order, today: date) -> list[dict]:
    end = last_work_day(order)
    handed = handed_in(s, order)
    total_days = (end - order.started_on).days + 1
    elapsed = (today - order.started_on).days + 1
    days_left = max((end - today).days, 0)
    report = []
    for group_id, members in member_progress(s, order, today).items():
        for m, p in members:
            expected = progress.expected_by(p.committed, elapsed, total_days)
            report.append({
                "group": group_id, "member": m.id, "name": m.name, "committed": p.committed, "made": p.made,
                "expected": expected, "rate": progress.rate(p), "can_still_make": progress.can_make(p, days_left),
                "days_out": p.days_out,
                "short": 0 if m.id in handed else max(progress.remaining(p) - progress.can_make(p, days_left), 0),
            })
    return report


# ---- moving work ----

def propose_moves(s: Session, order: Order, today: date) -> list[Transfer]:
    """Propose moves for members projected to fall short. Unanswered older proposals lapse."""
    lock_order(s, order)
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    going(order)
    reserved = {t.to_member for t in fulfilment.pending(s, order.id)}
    for t in s.scalars(select(Transfer).where(Transfer.order_id == order.id, Transfer.from_member.is_not(None),
                                              Transfer.status == TransferStatus.PROPOSED)):
        t.status = TransferStatus.LAPSED
    days_left = max((last_work_day(order) - today).days, 0)
    created = []
    handed = handed_in(s, order)
    busy = workload.busy(s, order.federation_id, today, besides=order.id)
    for group_id, members in member_progress(s, order, today).items():
        plan = progress.plan_moves([replace(p, elsewhere=member_owed(m, days_left + 1, busy)) for m, p in members if m.id not in handed and m.id not in reserved], days_left)
        for mv in plan.moves:
            t = Transfer(order_id=order.id, from_member=mv.from_member, to_member=mv.to_member,
                         pieces=mv.pieces, proposed_on=today)
            s.add(t)
            created.append(t)
        if plan.short:
            record(s, "moves.proposed", "system", {
                "order": order.id, "group": group_id, "day": today.isoformat(), "short": plan.short,
                "moves": [mv.__dict__ for mv in plan.moves], "unplaced": plan.unplaced,
            })
    s.flush()
    return created


def respond_transfer(s: Session, t: Transfer, accept: bool, day: date | None = None) -> Transfer:
    """The receiving member says yes or no. On yes, the pieces move from giver to receiver."""
    order = s.get(Order, t.order_id)
    lock_order(s, order)
    s.refresh(t)
    if t.status != TransferStatus.PROPOSED:
        raise WorkflowError(f"transfer is {t.status}")
    if t.reserve_pieces:
        return fulfilment.answer(s, order, t, accept, day or date.today())
    if not accept:
        t.status = TransferStatus.DECLINED
        record(s, "transfer.declined", t.to_member, {"order": t.order_id, "transfer": t.id})
        return t
    if gone := next((why for m, why in ((t.to_member, "she has handed in"), (t.from_member, "the giver has handed in"))
                     if moves.handed_in(s, order, m)), None):
        moves.lapse(s, t, gone)
        return t
    giver = moves.assignment(s, order, t.from_member)
    movable = giver.accepted - _made(s, t.order_id, t.from_member)
    pieces = min(t.pieces, max(movable, 0))
    if pieces == 0:
        t.status = TransferStatus.LAPSED
        record(s, "transfer.lapsed", "system", {"order": t.order_id, "transfer": t.id, "reason": "nothing left to move"})
        return t
    giver.accepted -= pieces
    giver.proposed = giver.accepted
    taker = moves.assignment(s, order, t.to_member)
    if taker is None:
        taker = Assignment(order_id=order.id, member_id=t.to_member, capacity=pieces, proposed=0, accepted=0)
        s.add(taker)
    taker.accepted = (taker.accepted or 0) + pieces
    # An open question about still more pieces stays open, on top of these.
    more = taker.status == AssignmentStatus.PROPOSED and taker.id is not None and taker.proposed + pieces > taker.accepted
    taker.proposed = taker.proposed + pieces if more else taker.accepted
    taker.status = AssignmentStatus.PROPOSED if more else AssignmentStatus.ACCEPTED
    t.pieces = pieces
    t.status = TransferStatus.ACCEPTED
    record(s, "transfer.accepted", t.to_member, {"order": t.order_id, "transfer": t.id, "from": t.from_member,
                                                  "to": t.to_member, "pieces": pieces})
    return t


# ---- quality ----

class Checker(Protocol):
    name: str

    def compare(self, sample: Path, photo: Path, spec: dict) -> list[dict]:
        """Return differences as [{"area": ..., "detail": ...}]. Observations only, never pass/fail."""
        ...


class ManualChecker:
    """Used when no vision agent is configured (quality.LyzrChecker): every photo goes to the leader to compare by eye."""

    name = "manual"

    def compare(self, sample: Path, photo: Path, spec: dict) -> list[dict]:
        return [{"area": "all", "detail": "Compare it with the sample yourself: no computer check is set up."}]


def set_sample(s: Session, order: Order, path: str, actor: str) -> None:
    order.sample_photo = path
    record(s, "quality.sample_set", actor, {"order": order.id, "photo": path})


def add_photo(s: Session, order: Order, member_id: str, path: str, checker: Checker) -> QualityCheck:
    if order.sample_photo is None:
        raise WorkflowError("upload the buyer-approved sample photo first")
    _assignment(s, order.id, member_id)
    flags = checker.compare(Path(order.sample_photo), Path(path), order.spec)
    qc = QualityCheck(order_id=order.id, member_id=member_id, photo=path, checker=checker.name, flags=flags)
    s.add(qc)
    s.flush()
    record(s, "quality.photo", member_id, {"order": order.id, "check": qc.id, "checker": checker.name, "flags": flags})
    return qc


def decide_quality(s: Session, qc: QualityCheck, leader: str, decision: QualityDecision, note: str | None) -> None:
    if qc.decision != QualityDecision.PENDING:
        raise WorkflowError(f"already decided: {qc.decision}")
    if decision == QualityDecision.PENDING:
        raise WorkflowError("decision must be pass or rework")
    member = s.get(Member, qc.member_id)
    if member.group.leader_id != leader:
        raise WorkflowError("only the member's group leader can decide")
    qc.decision, qc.decided_by, qc.note = decision, leader, note
    record(s, "quality.decided", leader, {"order": qc.order_id, "check": qc.id, "decision": decision, "note": note})
