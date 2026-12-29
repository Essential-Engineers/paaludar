"""The evening round and retries, so members don't have to remember or call in.

plan_round() queues tonight's calls; run_due() places those that are due, re-checking each one first;
sweep() and call_ended() decide whether a placed call was answered and queue a retry if not. Placing
is injected: the default creates a simulated call, and only scripts/scheduler.py --dial rings a real
(allowlisted) phone. A call is retried only if the scheduler placed it.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import alerts, calls, disbursements, payouts
from .core import schedule
from .models import (Absence, Assignment, AssignmentStatus, Call, CallJob, CheckIn, Group, Handover, JobStatus, Member, Order, OrderStatus,
                     Payout, PayoutLine, PayoutStatus, Transfer, TransferStatus)
from .production import last_work_day
from .services import WorkflowError, record
from .telephony import exotel

Placer = Callable[[Session, CallJob], Call]
GAVE_UP = "no answer after every try; her leader can enter it"
LEADER_GAVE_UP = "no answer after every try; the news stays on her screen"
LIVE = ("queued", "ringing", "in-progress", "dialled", None)  # anything else from Exotel is final


def simulated(s: Session, job: CallJob) -> Call:
    """Nobody's phone rings: the call waits for input from the simulator (POST /calls/{id}/input)."""
    call, _ = calls.start_call(s, job.flow, job.member_id, job.order_id, job.day, job.ref_id)
    return call


def _queue(s: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    res = s.execute(insert(CallJob).values(rows).on_conflict_do_nothing(
        index_elements=["member_id", "order_id", "flow", "day", "attempt"]).returning(CallJob.id))
    return len(res.all())  # only the new ones


def plan_round(s: Session, day: date) -> int:
    """Tonight's calls: a check-in for every member with accepted pieces in an order in production
    who hasn't handed them in yet,
    a call for each number or offer nobody has answered, for each account waiting to be confirmed, and a
    statement call for every member who hasn't voted on an open payout. Safe to run again."""
    due, rows = schedule.round_at(day), []
    for o in s.scalars(select(Order).where(Order.status == OrderStatus.IN_PRODUCTION, Order.cancelled_at.is_(None))):
        if not (o.started_on and o.started_on <= day <= last_work_day(o)):
            continue
        for t in s.scalars(select(Transfer).where(Transfer.order_id == o.id,
                                                   Transfer.status == TransferStatus.PROPOSED, Transfer.proposed_on <= day)):
            rows.append({"member_id": t.to_member, "order_id": o.id, "flow": "offer", "ref_id": t.id, "day": day})
        for a in s.scalars(select(Assignment).where(Assignment.order_id == o.id, Assignment.status == AssignmentStatus.PROPOSED)):
            rows.append({"member_id": a.member_id, "order_id": o.id, "flow": "accept", "ref_id": a.id, "day": day})
        handed = select(Handover.member_id).where(Handover.order_id == o.id)
        for m in s.scalars(select(Assignment.member_id).where(Assignment.order_id == o.id, Assignment.accepted > 0,
                                                              Assignment.member_id.not_in(handed))):
            rows.append({"member_id": m, "order_id": o.id, "flow": "checkin", "ref_id": None, "day": day})
    open_lines = select(PayoutLine.id, PayoutLine.member_id, Payout.order_id).join(Payout).where(
        Payout.status == PayoutStatus.VOTING, PayoutLine.vote.is_(None))
    for line_id, m, oid in s.execute(open_lines):
        rows.append({"member_id": m, "order_id": oid, "flow": "statement", "ref_id": line_id, "day": day})
    # A changed bank account or UPI ID, waiting for her PIN and her yes. The call is about her latest order.
    for m in s.scalars(select(Member).where(or_(Member.pending_upi_id.is_not(None), Member.pending_bank_account.is_not(None)))):
        oid = s.scalar(select(func.max(Assignment.order_id)).where(Assignment.member_id == m.id))
        if oid is not None:
            rows.append({"member_id": m.id, "order_id": oid, "flow": "account", "ref_id": None, "day": day})
    n = _queue(s, [r | {"attempt": 1, "reason": "round", "due_at": due, "status": JobStatus.PENDING} for r in rows])
    if n:
        record(s, "schedule.round", "scheduler", {"day": day.isoformat(), "calls": n})
    return n


def plan_leaders(s: Session, day: date) -> int:
    """This morning's calls to leaders (L-07): one per leader and order, about the evening before, only
    when there is something she hasn't been told. Safe to run again."""
    about, rows = day - timedelta(days=1), []
    for o in s.scalars(select(Order).where(Order.status == OrderStatus.IN_PRODUCTION, Order.cancelled_at.is_(None))):
        for gs in o.shares:
            g = s.get(Group, gs.group_id)
            if gs.proposed and alerts.pending(s, o, g.id, about):
                rows.append({"member_id": g.leader_id, "order_id": o.id, "flow": "leader", "ref_id": None, "day": day})
    n = _queue(s, [r | {"attempt": 1, "reason": "round", "due_at": schedule.leader_at(day), "status": JobStatus.PENDING}
                   for r in rows])
    if n:
        record(s, "schedule.leaders", "scheduler", {"day": day.isoformat(), "calls": n})
    return n


def _absent(s: Session, order_id: int, member_id: str, day: date) -> bool:
    for a in s.scalars(select(Absence).where(Absence.order_id == order_id, Absence.member_id == member_id)):
        if a.start <= day < a.start + timedelta(days=a.days):
            return True
    return False


def not_needed(s: Session, job: CallJob) -> str | None:
    """Why this call should no longer be placed, checked just before placing it."""
    member = s.get(Member, job.member_id)
    if member.status in ("leaving", "left"):
        return "she asked for no more calls"
    if job.flow in ("checkin", "accept", "offer", "leader") and s.get(Order, job.order_id).cancelled_at is not None:
        return "order is cancelled"
    if job.flow == "offer":
        t = s.get(Transfer, job.ref_id)
        if not t or t.status != TransferStatus.PROPOSED:
            return "offer no longer open"
        if _absent(s, job.order_id, job.member_id, job.day):
            return "away that day"
        return None
    if job.flow == "accept":
        a = s.get(Assignment, job.ref_id)
        return "already answered" if a is None or a.status != AssignmentStatus.PROPOSED else None
    if job.flow == "account":
        if disbursements.pending(member) is None:
            return "no account is waiting"
        return "PIN not set or locked; her leader must reset it" if not member.pin_hash or payouts.pin_locked(member) else None
    if job.flow == "checkin":
        order = s.get(Order, job.order_id)
        if order.status != OrderStatus.IN_PRODUCTION:
            return f"order is {order.status}"
        if s.scalar(select(exists().where(Handover.order_id == job.order_id, Handover.member_id == job.member_id))):
            return "already handed in her pieces"
        if s.scalar(select(exists().where(CheckIn.order_id == job.order_id, CheckIn.member_id == job.member_id,
                                          CheckIn.day == job.day))):
            return "already reported for the day"
        if _absent(s, job.order_id, job.member_id, job.day):
            return "away that day"
        return None
    if job.flow == "statement":
        line = s.get(PayoutLine, job.ref_id)
        if line is None or line.payout.status != PayoutStatus.VOTING:
            return "voting is not open"
        if line.vote is not None:
            return "already voted"
        if not member.pin_hash or payouts.pin_locked(member):
            return "PIN not set or locked; her leader must reset it"
        return None
    if job.flow == "leader":
        order, group = s.get(Order, job.order_id), alerts.leader_of(s, job.member_id)
        if order.status != OrderStatus.IN_PRODUCTION:
            return f"order is {order.status}"
        if group is None:
            return "no longer a group leader"
        if not alerts.pending(s, order, group.id, job.day - timedelta(days=1)):
            return "nothing new to tell her"  # e.g. she read it on the dashboard
        return None
    return f"no schedule for flow {job.flow}"


def _claim(s: Session, job: CallJob) -> bool:
    """Only one scheduler process may place a job."""
    res = s.execute(update(CallJob).where(CallJob.id == job.id, CallJob.status == JobStatus.PENDING)
                    .values(status=JobStatus.PLACING))
    s.commit()
    return res.rowcount == 1


def _skip(job: CallJob, why: str) -> None:
    job.status, job.note = JobStatus.SKIPPED, why


def run_due(s: Session, now: datetime, place: Placer = simulated, members: set[str] | None = None) -> list[CallJob]:
    """Place every due job (only `members`' when given). Returns the jobs handled."""
    q = select(CallJob).where(CallJob.status == JobStatus.PENDING, CallJob.due_at <= now).order_by(CallJob.due_at, CallJob.id)
    if members is not None:
        q = q.where(CallJob.member_id.in_(members))
    done = []
    for job in s.scalars(q).all():
        if not _claim(s, job):
            continue
        if now >= schedule.cutoff(job.day):
            _skip(job, "too late in the evening")
        elif why := not_needed(s, job):
            _skip(job, why)
        else:
            try:
                call = place(s, job)
                job.status, job.call_id, job.placed_at = JobStatus.PLACED, call.id, now
            except (exotel.TelephonyError, WorkflowError) as e:
                s.rollback()
                job = s.get(CallJob, job.id)
                _skip(job, str(e))  # e.g. not an allowlisted number: never retried
        record(s, "schedule.call", "scheduler", {"job": job.id, "member": job.member_id, "flow": job.flow,
                                                 "attempt": job.attempt, "status": job.status, "note": job.note})
        s.commit()
        done.append(job)
    return done


def _answered(call: Call) -> bool:
    return call.done and not call.state.get("data", {}).get("gave_up")


def call_ended(s: Session, call: Call, now: datetime) -> CallJob | None:
    """Settle the job behind a finished call: answered, or missed with a retry or a give-up."""
    job = s.scalars(select(CallJob).where(CallJob.call_id == call.id)).first()
    if job is None or job.status != JobStatus.PLACED:
        return None  # a manual call, or already settled
    if _answered(call):
        job.status = JobStatus.ANSWERED
        return job
    job.status = JobStatus.MISSED
    when = schedule.next_try(now, job.attempt, job.day)
    if when is not None:
        _queue(s, [{"member_id": job.member_id, "order_id": job.order_id, "flow": job.flow, "ref_id": job.ref_id,
                    "day": job.day, "attempt": job.attempt + 1, "reason": "retry", "due_at": when,
                    "status": JobStatus.PENDING}])
    else:
        job.note = LEADER_GAVE_UP if job.flow == "leader" else GAVE_UP
        record(s, "call.gave_up", "scheduler", {"member": job.member_id, "order": job.order_id, "flow": job.flow,
                                                "day": job.day.isoformat(), "attempts": job.attempt})
    return job


def sweep(s: Session, now: datetime) -> list[CallJob]:
    """Settle placed calls that have finished, or have had no outcome for too long."""
    settled = []
    for job in s.scalars(select(CallJob).where(CallJob.status == JobStatus.PLACED)).all():
        call = s.get(Call, job.call_id)
        over = call.done or call.provider_status not in LIVE or now - job.placed_at >= schedule.STALE
        if over and call_ended(s, call, now):
            settled.append(job)
    s.commit()
    return settled


def tick(s: Session, now: datetime, place: Placer = simulated, members: set[str] | None = None) -> dict:
    """One pass of the loop: plan the leaders' morning calls and tonight's round once it is time, settle
    finished calls, place due ones."""
    day = schedule.today(now)
    planned = plan_round(s, day) if schedule.in_round(now) else 0
    planned += plan_leaders(s, day) if schedule.in_leader_round(now) else 0
    s.commit()
    settled = sweep(s, now)
    placed = run_due(s, now, place, members)
    return {"planned": planned, "settled": len(settled), "handled": len(placed)}


def jobs_for(s: Session, day: date) -> list[dict]:
    """What the operator sees: every call for the day and how it went (P-06)."""
    names = dict(s.execute(select(Member.id, Member.name)).all())
    return [{"job": j.id, "member": j.member_id, "name": names.get(j.member_id), "order": j.order_id, "flow": j.flow,
             "attempt": j.attempt, "reason": j.reason, "due_at": j.due_at.isoformat(), "status": j.status,
             "call": j.call_id, "note": j.note}
            for j in s.scalars(select(CallJob).where(CallJob.day == day).order_by(CallJob.member_id, CallJob.flow,
                                                                                CallJob.attempt))]


def gave_up(s: Session, day: date) -> list[CallJob]:
    """Calls nobody answered after every try: for a check-in her leader can enter the count (L-08)."""
    return list(s.scalars(select(CallJob).where(CallJob.day == day, CallJob.status == JobStatus.MISSED,
                                                CallJob.note.in_((GAVE_UP, LEADER_GAVE_UP)))
                          .order_by(CallJob.member_id)))
