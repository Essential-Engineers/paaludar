"""What the leader and federation screens show, one call per screen. Read only.

Never includes a full UPI ID, account number or anything about a PIN beyond whether it is locked:
destinations are masked, as everywhere outside the members table.
"""

from dataclasses import asdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import advances, alerts, briefing, disbursements, family, fulfilment, inspection, materials, moves, payouts, scheduler, trades
from .core.money import format_inr
from .db import settings
from .models import (
    Absence,
    Assignment,
    AssignmentStatus,
    BuyerPayment,
    CallJob,
    CheckIn,
    Delivery,
    Disbursement,
    Event,
    Group,
    Handover,
    Member,
    Order,
    OrderStatus,
    Payout,
    QualityCheck,
    QualityDecision,
)
from .production import last_work_day, progress_report
from .services import WorkflowError, unanswered


def orders(s: Session) -> list[dict]:
    asked: dict[int, set[str]] = {}  # a group keeps its page when its share went back or the order was cancelled
    for oid, gid in s.execute(select(Assignment.order_id, Member.group_id).join(Member).distinct()):
        asked.setdefault(oid, set()).add(gid)
    rows = list(s.scalars(select(Order).order_by(Order.id)))
    seen: dict[int, int] = {}  # the buyer's order -> rounds so far
    out = []
    for o in rows:
        top = o.parent_id or o.id
        seen[top] = seen.get(top, 0) + 1
        out.append({"id": o.id, "buyer": o.buyer, "product": o.product, "quantity": o.quantity, "due": o.due, "status": o.status,
                    "round": seen[top], "groups": [gs.group_id for gs in o.shares
                                                    if gs.proposed or gs.group_id in asked.get(o.id, set())]})
    return out[::-1]


def _order_head(o: Order, day: date) -> dict:
    end = last_work_day(o)
    return {"id": o.id, "federation": o.federation_id, "buyer": o.buyer, "product": o.product, "quantity": o.quantity, "due": o.due,
            "trade": o.trade, "trade_label": trades.label(o.trade),
            "status": o.status, "started_on": o.started_on, "last_work_day": end, "has_sample": o.sample_photo is not None,
            "reserve": o.reserve, "price": o.price_per_piece, "value": o.price_per_piece * o.quantity,
            "days_left": max((end - day).days, 0) if o.started_on and o.cancelled_at is None else None,
            "checked": o.checked, "round": 1, "cancelled": o.cancelled_at is not None,
            "price_inr": format_inr(o.price_per_piece), "material_inr": format_inr(o.material_per_piece)}


# The order's life, as both screens show it. Each group moves through these on its own.
STEPS = ("cost", "split", "members", "making", "delivery", "vote", "paid")
# With the federation buying the material: the sample and the material come before the members are asked.
CHECKED_STEPS = ("cost", "split", "ready", "members", "making", "delivery", "vote", "paid")
STEP_OF = {"cost": "cost", "split": "split", "approve": "split", "brief": "members", "share": "members", "asking": "members", "nobody": "members",
           "returned": "members",
           "material": "ready", "inspect": "delivery", "fixing": "delivery", "making": "making", "receipt": "delivery", "close": "delivery", "prepare": "vote", "open_vote": "vote",
           "voting": "vote", "release": "vote", "paying": "paid", "paid": "paid", "loss": "vote", "stopped": "paid"}


def _steps(o: Order) -> tuple[str, ...]:
    return CHECKED_STEPS if o.checked else STEPS


def _last(s: Session, kind: str, order_id: int) -> dict | None:
    return s.scalars(select(Event.payload).where(Event.kind == kind, Event.payload["order"].as_integer() == order_id)
                     .order_by(Event.seq.desc()).limit(1)).first()


def group_stage(s: Session, o: Order, group_id: str) -> dict:
    """Where one group is, and who acts next. The rules are the workflow's own: a step shows here
    only when the call behind it would be accepted."""
    if o.status in (OrderStatus.DRAFT, OrderStatus.COSTED, OrderStatus.SPLIT_PROPOSED):
        stage = {OrderStatus.DRAFT: "cost", OrderStatus.COSTED: "split", OrderStatus.SPLIT_PROPOSED: "approve"}[o.status]
        return {"stage": stage, "step": STEP_OF[stage], "who": "federation"}
    rows = s.execute(select(Assignment, Member).join(Member).where(
        Assignment.order_id == o.id, Member.group_id == group_id).order_by(Member.id)).all()
    out = {"asked": len(rows), "answered": sum(1 for a, _ in rows if not unanswered(a))}
    d = s.scalars(select(Delivery).where(Delivery.order_id == o.id, Delivery.group_id == group_id)).first()
    p = s.scalars(select(Payout).where(Payout.order_id == o.id, Payout.group_id == group_id)).first()
    handed = {h.member_id for h in s.scalars(select(Handover).where(Handover.order_id == o.id))}
    working = [(a, m) for a, m in rows if a.accepted]
    out["handovers_missing"] = [m.name for a, m in working if m.id not in handed]
    if d is None and not working and o.cancelled_at is not None:
        stage, who = "stopped", None
    elif not rows and (why := briefing.holds(s, o, group_id)):
        # The sample comes first. The leader acts only once her group's copy is on its way.
        sent = briefing.copy_sent(s, o, group_id)
        stage, who = "brief", "leader" if sent else "federation"
        out["waits_for"] = why
    elif not rows and (why := materials.holds(s, o, group_id)):
        stage, who = "material", "leader" if materials.coming(s, o, group_id) else "federation"
        out["waits_for"] = why
    elif not rows:
        stage, who = "share", "leader"
    elif out["answered"] < out["asked"]:
        stage, who = "asking", "members"
    elif not working and d is None and not next((gs.proposed for gs in o.shares if gs.group_id == group_id), 0):
        stage, who = "returned", None  # and their share has gone back
    elif not working and d is None:
        stage, who = "nobody", "leader"  # every member said no: the share goes back to the federation
    elif d is None:
        stage, who = ("making", "leader") if out["handovers_missing"] else {
            "check": ("inspect", "federation"), "fixing": ("fixing", "leader"), "ok": ("receipt", "federation")}[inspection.dispatch(s, o, group_id)]
    elif not d.closed_by:
        stage, who = "close", "federation"
    elif p is None and (lost := payouts.uncovered_costs(s, o, group_id)):
        stage, who = "loss", None  # the buyer took too few pieces to pay for the material: there is no pay to share
        out["lost_inr"] = format_inr(lost)
    elif p is None:
        stage, who = "prepare", "leader"
    elif p.status == "draft":
        stage, who = "open_vote", "leader"
    elif p.status == "voting":
        stage, who = "voting", "members"
    elif p.status == "approved":
        stage, who = ("paying", "federation") if p.disbursements else ("release", "federation")
    else:
        stage, who = "paid", None
    return out | {"stage": stage, "step": "ready" if stage == "brief" and o.checked else STEP_OF[stage], "who": who}


def _quote(s: Session, o: Order) -> dict | None:
    q = _last(s, "order.costed", o.id)
    if q is None:
        return None
    keys = ("labour_per_piece", "overhead_per_piece", "cost_per_piece", "floor_price_per_piece", "buyer_price_per_piece",
            "gap_per_piece", "gap_total", "daily_wage")
    return {k: q[k] for k in keys} | {"below_cost": q["below_cost"], "below_floor": q["below_floor"],
                                      "material_per_piece": o.material_per_piece}


def _account(s: Session, m: Member) -> dict:
    d, p = disbursements.destination(m), disbursements.pending(m)
    return {"to": d.masked if d else None, "method": d.method if d else None,
            "proposed": p.masked if p else None,
            "proposed_by_leader": bool(p) and m.pending_by == m.group.leader_id != m.id} | disbursements.shared_view(s, m)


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
    handovers = {h.member_id: h for h in s.scalars(select(Handover).where(Handover.order_id == o.id))}
    progress = {r["member"]: r for r in progress_report(s, o, day) if r["group"] == group_id} if o.started_on else {}
    today = {c.member_id: c.made for c in s.scalars(select(CheckIn).where(CheckIn.order_id == o.id, CheckIn.day == day))}
    jobs: dict[str, CallJob] = {}
    for j in s.scalars(select(CallJob).where(CallJob.order_id == o.id, CallJob.day == day, CallJob.flow == "checkin")
                       .order_by(CallJob.attempt)):
        jobs[j.member_id] = j  # the latest try
    unreached = {j.member_id for j in scheduler.gave_up(s, day) if j.order_id == o.id and j.flow == "checkin"}
    pending_photos = s.scalars(select(QualityCheck).join(Member).where(
        QualityCheck.order_id == o.id, Member.group_id == group_id,
        QualityCheck.decision == QualityDecision.PENDING).order_by(QualityCheck.id)).all()
    names = {m.id: m.name for m in g.members}
    pay = s.scalars(select(Payout).where(Payout.order_id == o.id, Payout.group_id == group_id)).first()
    lines = {ln.member_id: ln for ln in pay.lines} if pay is not None and pay.status == "voting" else {}
    offers = {t.to_member: t for t in moves.open_moves(s, o.id)}
    looked = inspection.checks(s, o) if o.checked else {}
    members = []
    for m in g.members:
        a, p = assignments.get(m.id), progress.get(m.id, {})
        absences = s.scalars(select(Absence).where(Absence.order_id == o.id, Absence.member_id == m.id)).all()
        away = _absent(absences, day)
        h, j = handovers.get(m.id), jobs.get(m.id)
        # what her phone would ring with now; played on screen through the same call flow
        can_call = []
        if offer := offers.get(m.id):
            can_call.append({"flow": "offer", "ref": offer.id, "pieces": offer.pieces,
                             "giver": names.get(offer.from_member) if offer.from_member else None})
        if a is not None and a.status == AssignmentStatus.PROPOSED:
            can_call.append({"flow": "accept", "ref": a.id})
        if (o.status == OrderStatus.IN_PRODUCTION and a is not None and a.accepted and h is None and away is None
                and o.started_on and o.started_on <= day):
            can_call.append({"flow": "checkin", "ref": None})
        if (ln := lines.get(m.id)) is not None and ln.vote is None and m.pin_hash and not payouts.pin_locked(m):
            can_call.append({"flow": "statement", "ref": ln.id})
        if disbursements.pending(m) is not None and m.pin_hash and not payouts.pin_locked(m):
            can_call.append({"flow": "account", "ref": None})
        pieces = None
        if o.checked and a is not None and a.accepted:
            st = inspection.status(looked.get(m.id, []))
            pieces = st | {"midway_due": h is None and inspection.midway_due(st, a.accepted, p.get("made", 0)), "label": inspection.label(o, m.id)}
        members.append({
            "id": m.id, "name": m.name, "language": m.language, "is_leader": m.id == g.leader_id,
            "assignment": None if a is None else {"id": a.id, "proposed": a.proposed, "accepted": a.accepted,
                                                  "status": a.status, "capacity": a.capacity},
            "made": p.get("made", 0), "expected": p.get("expected"), "short": p.get("short", 0),
            "made_today": today.get(m.id), "away": None if away is None else {"reason": away.reason, "days": away.days,
                                                                               "start": away.start},
            "call_tonight": None if j is None else {"status": j.status, "attempt": j.attempt, "note": j.note},
            "unreached": m.id in unreached,
            "handed_in": None if h is None else {"handed_in": h.handed_in, "passed": h.passed, "material_faults": h.material_faults},
            "pieces": pieces,
            "pin_locked": payouts.pin_locked(m), "account": _account(s, m), "calls": can_call,
        })
    return {"order": _order_head(o, day) | {"round": family.number(s, o)}, "day": day,
            "group": {"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id,
                      "leader_name": next((m.name for m in g.members if m.id == g.leader_id), None), "share": share},
            "uncovered": moves.missing(s, o, group_id), "members": members, "photos_waiting": len(pending_photos),
            "photos": [{"id": q.id, "member": q.member_id, "name": names.get(q.member_id), "checker": q.checker,
                        "flags": q.flags, "at": q.created_at} for q in pending_photos],
            "payout": _payout(s, o, group_id), "not_told": alerts.pending(s, o, group_id, day),
            "advance": advances.view(s, o, group_id), "stage": group_stage(s, o, group_id), "steps": _steps(o),
            "material": materials.leader_view(s, o, group_id), "dispatch": inspection.dispatch_view(s, o, group_id),
            "delivery": _delivery(s, o, group_id)}


def _delivery(s: Session, o: Order, group_id: str) -> dict | None:
    d = s.scalars(select(Delivery).where(Delivery.order_id == o.id, Delivery.group_id == group_id)).first()
    return None if d is None else {"sent": d.sent, "accepted": d.accepted, "day": d.day, "closed": d.closed_by is not None}


def _hand(s: Session, d: Disbursement) -> dict:
    m = s.get(Member, d.line.member_id) if d.line else None
    return {"id": d.id, "member": m.id if m else None, "name": m.name if m else None, "amount_inr": format_inr(d.amount),
            "method": d.method, "to": d.to, "ref": None if d.method == "cash" else d.provider_ref}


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
        failed = [{"line": ln.id, "member": ln.member_id, "name": (m := s.get(Member, ln.member_id)).name, "reason": v["reason"],
                   "proposed": d2.masked if (d2 := disbursements.pending(m)) else None}
                  for ln in (p.lines if p else [])
                  if (v := disbursements.paid_view(ln)) and v["status"] == "failed"]
        hs = s.scalars(select(Handover).join(Member).where(Handover.order_id == o.id, Member.group_id == g.id)).all()
        groups.append({
            "id": g.id, "name": g.name, "village": g.village, "share": gs.proposed, "capacity": gs.capacity,
            "leader": g.leader_id, "stage": group_stage(s, o, g.id),
            "handed_in": sum(h.handed_in for h in hs), "passed": sum(h.passed for h in hs),
            "committed": sum(r["committed"] for r in rows), "made": sum(r["made"] for r in rows),
            "expected": sum(r["expected"] for r in rows), "short": sum(r["short"] for r in rows),
            "behind": sorted(r["name"] for r in rows if r["short"] > 0),
            "shared_accounts": [{"member": m.id, "name": m.name, **v} for m in g.members
                                if (v := disbursements.shared_view(s, m))["shared_with"]],
            "delivery": None if d is None else {"sent": d.sent, "accepted": d.accepted, "closed": d.closed_by is not None},
            "advance": advances.view(s, o, g.id), "dispatch": inspection.dispatch_view(s, o, g.id),
            "bundles": inspection.bundles(s, o, g.id) if d is not None or hs else [],
            "payout": None if p is None else {
                "status": p.status, "received": p.received, "received_inr": format_inr(p.received),
                "labour_pool_inr": format_inr(p.labour_pool), "group_fund_inr": format_inr(p.group_fund),
                "members": len([ln for ln in p.lines if ln.share > 0]), "paid_members": paid_members,
                "failed": failed, "by_hand": settings.pays_by_hand,
                # by hand: what is still to pay, what was paid, and whose vote was given on someone else's phone
                "to_pay": [_hand(s, x) for x in disbursements.to_pay(p)],
                "paid_by_hand": [_hand(s, x) for x in p.disbursements if x.provider == disbursements.BY_HAND and x.status == "processed"],
                "in_person": [s.get(Member, ln.member_id).name for ln in p.lines if payouts.statement(ln)["in_person"]],
                "fund_payment": disbursements.fund_view(p),
                "vote": asdict(payouts.tally(p)),
                # what the buyer's money lacks if this group were released next (the release check)
                "short_inr": None if p.disbursements else format_inr(max(
                    disbursements.released_except(s, o.id, p) + p.received - disbursements.buyer_paid(s, o.id), 0)),
            },
            "deducted_inr": format_inr(payouts.deducted(s, o, g.id)),
        })
    fam = family.view(s, o)
    payments = s.scalars(select(BuyerPayment).where(BuyerPayment.order_id.in_([x["id"] for x in fam["rounds"]]))
                         .order_by(BuyerPayment.id)).all()
    paid = fam["money"]["paid"]
    calls = scheduler.jobs_for(s, day)
    missed = [j for j in scheduler.gave_up(s, day) if j.order_id == o.id]
    tally: dict[str, int] = {}
    for c in calls:
        if c["order"] == o.id and c["flow"] != "leader":  # the leaders' calls are in the morning
            tally[c["status"]] = tally.get(c["status"], 0) + 1
    split = _last(s, "order.split_proposed", o.id) if o.shares else None
    receipts = list(deliveries.values())
    return {"order": _order_head(o, day) | {"round": fam["round"]}, "day": day, "groups": groups, "steps": _steps(o),
            "material": materials.federation_view(s, o),
            "reports": [r | {"whose": inspection.whose(s, o, r["label"])} for r in inspection.reports_out(s, o)],
            "fulfilment": fulfilment.totals(o, receipts),
            "reserve_plan": fulfilment.plan(s, o, day, progress, receipts),
            "family": fam,
            "stage": None if o.cancelled_at is not None else group_stage(s, o, "") if not groups or o.status in (
                OrderStatus.DRAFT, OrderStatus.COSTED, OrderStatus.SPLIT_PROPOSED) else None,
            "quote": _quote(s, o),
            "split": None if split is None else {"unplaced": split["unplaced"], "reserve": o.reserve,
                                                 "days": split["days"], "notes": split["notes"],
                                                 "left_out": [{"id": gid, "name": g.name if (g := s.get(Group, gid)) else gid}
                                                              for gid in split.get("left_out", [])]},
            "buyer": {**fam["money"], "paid": paid, "paid_inr": format_inr(paid),
                      "payments": [{"ref": bp.ref, "amount_inr": format_inr(bp.amount), "day": bp.day, "refund": bp.amount < 0}
                                   for bp in payments]},
            "calls_tonight": tally,
            "unreached": [{"member": j.member_id, "flow": j.flow} for j in missed if j.flow != "leader"],
            "leaders_unreached": [{"member": j.member_id, "group": s.get(Member, j.member_id).group_id}
                                  for j in missed if j.flow == "leader"]}
