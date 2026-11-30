"""What the leader and federation screens show, one call per screen. Read only.

Never includes a full UPI ID, account number or anything about a PIN beyond whether it is locked:
destinations are masked, as everywhere outside the members table.
"""

from dataclasses import asdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import advances, alerts, disbursements, payouts, scheduler
from .core.money import format_inr
from .models import (Absence, Assignment, BuyerPayment, CallJob, CheckIn, Delivery, Group, Handover, Member, Order,
                     Payout, QualityCheck, QualityDecision)
from .production import last_work_day, progress_report
from .services import WorkflowError


def orders(s: Session) -> list[dict]:
    return [{"id": o.id, "buyer": o.buyer, "product": o.product, "quantity": o.quantity, "due": o.due,
             "status": o.status, "groups": [gs.group_id for gs in o.shares if gs.proposed]}
            for o in s.scalars(select(Order).order_by(Order.id.desc()))]


def _order_head(o: Order, day: date) -> dict:
    end = last_work_day(o)
    return {"id": o.id, "federation": o.federation_id, "buyer": o.buyer, "product": o.product, "quantity": o.quantity, "due": o.due,
            "status": o.status, "started_on": o.started_on, "last_work_day": end, "has_sample": o.sample_photo is not None,
            "days_left": max((end - day).days, 0) if o.started_on else None,
            "price_inr": format_inr(o.price_per_piece), "material_inr": format_inr(o.material_per_piece)}


def _account(s: Session, m: Member) -> dict:
    d, p = disbursements.destination(m), disbursements.pending(m)
    return {"to": d.masked if d else None, "method": d.method if d else None,
            "proposed": p.masked if p else None} | disbursements.shared_view(s, m)


def _absent(absences: list[Absence], day: date) -> Absence | None:
    return next((a for a in absences if a.start <= day < a.start + timedelta(days=a.days)), None)


def _payout(s: Session, o: Order, group_id: str) -> dict | None:
    try:
        return payouts.payout_report(s, o, group_id)
    except WorkflowError:
        return None


def leader_view(s: Session, o: Order, group_id: str, day: date) -> dict:
    g = s.get(Group, group_id)
    if g is None:
        raise WorkflowError("unknown group")
    share = next((gs.proposed for gs in o.shares if gs.group_id == group_id), 0)
    assignments = {a.member_id: a for a in s.scalars(select(Assignment).join(Member).where(
        Assignment.order_id == o.id, Member.group_id == group_id))}
    progress = {r["member"]: r for r in progress_report(s, o, day) if r["group"] == group_id} if o.started_on else {}
    today = {c.member_id: c.made for c in s.scalars(select(CheckIn).where(CheckIn.order_id == o.id, CheckIn.day == day))}
    handovers = {h.member_id: h for h in s.scalars(select(Handover).where(Handover.order_id == o.id))}
    jobs: dict[str, CallJob] = {}
    for j in s.scalars(select(CallJob).where(CallJob.order_id == o.id, CallJob.day == day, CallJob.flow == "checkin")
                       .order_by(CallJob.attempt)):
        jobs[j.member_id] = j  # the latest try
    unreached = {j.member_id for j in scheduler.gave_up(s, day) if j.order_id == o.id and j.flow == "checkin"}
    pending_photos = s.scalars(select(QualityCheck).join(Member).where(
        QualityCheck.order_id == o.id, Member.group_id == group_id,
        QualityCheck.decision == QualityDecision.PENDING).order_by(QualityCheck.id)).all()
    names = {m.id: m.name for m in g.members}
    members = []
    for m in g.members:
        a, p = assignments.get(m.id), progress.get(m.id, {})
        absences = s.scalars(select(Absence).where(Absence.order_id == o.id, Absence.member_id == m.id)).all()
        away = _absent(absences, day)
        h, j = handovers.get(m.id), jobs.get(m.id)
        members.append({
            "id": m.id, "name": m.name, "language": m.language, "is_leader": m.id == g.leader_id,
            "assignment": None if a is None else {"id": a.id, "proposed": a.proposed, "accepted": a.accepted,
                                                  "status": a.status, "capacity": a.capacity},
            "made": p.get("made", 0), "expected": p.get("expected"), "short": p.get("short", 0),
            "made_today": today.get(m.id), "away": None if away is None else {"reason": away.reason, "days": away.days,
                                                                               "start": away.start},
            "call_tonight": None if j is None else {"status": j.status, "attempt": j.attempt, "note": j.note},
            "unreached": m.id in unreached,
            "handed_in": None if h is None else {"handed_in": h.handed_in, "passed": h.passed},
            "pin_locked": payouts.pin_locked(m), "account": _account(s, m),
        })
    return {"order": _order_head(o, day), "day": day,
            "group": {"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id,
                      "leader_name": next((m.name for m in g.members if m.id == g.leader_id), None), "share": share},
            "members": members, "photos_waiting": len(pending_photos),
            "photos": [{"id": q.id, "member": q.member_id, "name": names.get(q.member_id), "checker": q.checker,
                        "flags": q.flags, "at": q.created_at} for q in pending_photos],
            "payout": _payout(s, o, group_id), "not_told": alerts.pending(s, o, group_id, day),
            "advance": advances.view(s, o, group_id)}


def federation_view(s: Session, o: Order, day: date) -> dict:
    progress = progress_report(s, o, day) if o.started_on else []
    deliveries = {d.group_id: d for d in s.scalars(select(Delivery).where(Delivery.order_id == o.id))}
    groups = []
    for gs in o.shares:
        if not gs.proposed:
            continue
        g = s.get(Group, gs.group_id)
        rows = [r for r in progress if r["group"] == g.id]
        d = deliveries.get(g.id)
        p = s.scalars(select(Payout).where(Payout.order_id == o.id, Payout.group_id == g.id)).first()
        paid_members = sum(1 for ln in p.lines if (v := disbursements.paid_view(ln)) and v["status"] == "processed") \
            if p else 0
        failed = [{"line": ln.id, "member": ln.member_id, "reason": v["reason"]} for ln in (p.lines if p else [])
                  if (v := disbursements.paid_view(ln)) and v["status"] == "failed"]
        groups.append({
            "id": g.id, "name": g.name, "village": g.village, "share": gs.proposed,
            "committed": sum(r["committed"] for r in rows), "made": sum(r["made"] for r in rows),
            "expected": sum(r["expected"] for r in rows), "short": sum(r["short"] for r in rows),
            "behind": sorted(r["name"] for r in rows if r["short"] > 0),
            "shared_accounts": [{"member": m.id, "name": m.name, **v} for m in g.members
                                if (v := disbursements.shared_view(s, m))["shared_with"]],
            "delivery": None if d is None else {"sent": d.sent, "accepted": d.accepted, "closed": d.closed_by is not None},
            "advance": advances.view(s, o, g.id),
            "payout": None if p is None else {
                "status": p.status, "received": p.received, "received_inr": format_inr(p.received),
                "labour_pool_inr": format_inr(p.labour_pool), "group_fund_inr": format_inr(p.group_fund),
                "members": len([ln for ln in p.lines if ln.share > 0]), "paid_members": paid_members,
                "failed": failed, "fund_payment": disbursements.fund_view(p),
                "vote": asdict(payouts.tally(p)),
                # what the buyer's money lacks if this group were released next (the release check)
                "short_inr": None if p.disbursements else format_inr(max(
                    disbursements.released_except(s, o.id, p) + p.received - disbursements.buyer_paid(s, o.id), 0)),
            },
            "deducted_inr": format_inr(payouts.deducted(s, o, g.id)),
        })
    payments = s.scalars(select(BuyerPayment).where(BuyerPayment.order_id == o.id).order_by(BuyerPayment.id)).all()
    paid = sum(bp.amount for bp in payments)
    calls = scheduler.jobs_for(s, day)
    missed = [j for j in scheduler.gave_up(s, day) if j.order_id == o.id]
    tally: dict[str, int] = {}
    for c in calls:
        if c["order"] == o.id and c["flow"] != "leader":  # the leaders' calls are in the morning
            tally[c["status"]] = tally.get(c["status"], 0) + 1
    return {"order": _order_head(o, day), "day": day, "groups": groups,
            "buyer": {"paid": paid, "paid_inr": format_inr(paid),
                      "payments": [{"ref": bp.ref, "amount_inr": format_inr(bp.amount), "day": bp.day} for bp in payments]},
            "calls_tonight": tally,
            "unreached": [{"member": j.member_id, "flow": j.flow} for j in missed if j.flow != "leader"],
            "leaders_unreached": [{"member": j.member_id, "group": s.get(Member, j.member_id).group_id}
                                  for j in missed if j.flow == "leader"]}
