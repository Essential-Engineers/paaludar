"""Is the work good? Checked at every step, always by a person: the computer only points things out.

1. First piece: a member's first piece is passed before she may hand anything in, and best before she makes more.
2. Midway: her leader looks at a few.
3. Handover: her leader looks at every piece (delivery.record_handover). Rework must have been passed first.
4. Before dispatch: the federation looks at some from each group. Too many faults, and the batch goes back.
5. The buyer reports a fault from their page, with a photo and the bundle's label.

How many to look at, and how many faults are too many, are provisional: a federation should confirm them.
"""

import re
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import briefing, family, moves
from .core.money import ceil_div
from .models import (Assignment, BuyerReport, Delivery, DispatchCheck, Group, Handover, Member, Order, OrderStatus, QualityCheck,
                     QualityDecision)
from .services import WorkflowError, going, lock_order, now, record

FOR_NEW_ORDERS = True  # new orders go through these steps and through materials.py
KINDS = ("first", "middle", "photo")
MIDWAY_FROM = 10  # a member with fewer pieces than this has no midway check
FEWEST, MOST, ONE_IN = 8, 50, 25  # dispatch: a tenth of the pieces within these, and one fault allowed for every 25 looked at
OPEN_REPORTS = 10


# ---- a member's pieces ----

def checks(s: Session, order: Order) -> dict[str, list[QualityCheck]]:
    out: dict[str, list[QualityCheck]] = {}
    for q in s.scalars(select(QualityCheck).where(QualityCheck.order_id == order.id).order_by(QualityCheck.id)):
        out.setdefault(q.member_id, []).append(q)
    return out


def status(rows: list[QualityCheck]) -> dict:
    """first: passed | rework | waiting | None. open: something was sent back, or a photo waits for the leader."""
    last = rows[-1] if rows else None
    passed = any(q.decision == QualityDecision.PASS for q in rows)
    waiting = any(q.decision == QualityDecision.PENDING for q in rows)
    rework = last is not None and last.decision == QualityDecision.REWORK
    return {"first": "passed" if passed else "waiting" if waiting else "rework" if rework else None, "open": waiting or rework,
            "note": last.note if rework else None, "middle": any(q.kind == "middle" for q in rows)}


def midway_due(st: dict, accepted: int, made: int) -> bool:
    return st["first"] == "passed" and not st["open"] and not st["middle"] and accepted >= MIDWAY_FROM and 2 * made >= accepted


def check_pieces(s: Session, order: Order, member_id: str, kind: str, pieces: int, faulty: int, note: str | None, leader: str) -> QualityCheck:
    """The leader held her pieces against the sample. Any fault: rework, which stays open until a later check passes."""
    lock_order(s, order)
    m, a = s.get(Member, member_id), moves.assignment(s, order, member_id)
    if m is None or m.group.leader_id != leader:
        raise WorkflowError("only the member's group leader can check her pieces")
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    going(order)
    if a is None or not a.accepted:
        raise WorkflowError("member has no accepted pieces in this order")
    if moves.handed_in(s, order, member_id):
        raise WorkflowError("she has handed in; count her pieces again instead")
    if kind not in ("first", "middle"):
        raise WorkflowError("say which check it is")
    st = status(checks(s, order).get(member_id, []))
    if kind == "first" and st["first"] == "passed":
        raise WorkflowError("her first piece has passed already")
    if kind == "middle" and st["first"] != "passed":
        raise WorkflowError("check her first piece first")
    if st["first"] == "waiting":
        raise WorkflowError("a photo of her piece waits for you; answer that first")
    if kind == "first":
        pieces, faulty = 1, 1 if faulty else 0
    if not 0 < pieces <= a.accepted or not 0 <= faulty <= pieces:
        raise WorkflowError(f"look at 1 to {a.accepted} pieces, and write how many of them had a fault")
    note = re.sub(r"\s+", " ", note or "").strip()[:500] or None
    if faulty and not note:
        raise WorkflowError("say what she needs to fix")
    q = QualityCheck(order_id=order.id, member_id=member_id, kind=kind, pieces=pieces, faulty=faulty, photo=None, checker="by hand", flags=[],
                     decision=QualityDecision.REWORK if faulty else QualityDecision.PASS, decided_by=leader, note=note)
    s.add(q)
    s.flush()
    record(s, "quality.checked", leader, {"order": order.id, "check": q.id, "member": member_id, "kind": kind, "pieces": pieces, "faulty": faulty,
                                          "decision": q.decision})
    return q


def keeps_back(s: Session, order: Order, member_id: str, handed_in: int) -> str | None:
    """Why her pieces can't be taken in yet. Nothing is asked of someone who made nothing, or once the order is cancelled."""
    if not order.checked or not handed_in or order.cancelled_at is not None:
        return None
    st = status(checks(s, order).get(member_id, []))
    if st["first"] is None:
        return "check her first piece against the sample first"
    if st["open"]:
        return "a photo of her piece waits for your answer" if st["first"] == "waiting" or not st["note"] else \
            f"you sent pieces back to her ({st['note'].rstrip('.')}); check them again first"
    return None


# ---- before a group's pieces leave ----

def to_look_at(lot: int) -> int:
    return min(lot, max(FEWEST, min(MOST, ceil_div(lot, 10))))


def allowed(looked_at: int) -> int:
    return looked_at // ONE_IN


def _handed(s: Session, order: Order, group_id: str) -> dict[str, Handover]:
    return {h.member_id: h for h in s.scalars(select(Handover).join(Member).where(
        Handover.order_id == order.id, Member.group_id == group_id).order_by(Handover.member_id))}


def last_check(s: Session, order: Order, group_id: str) -> DispatchCheck | None:
    return s.scalars(select(DispatchCheck).where(DispatchCheck.order_id == order.id, DispatchCheck.group_id == group_id)
                     .order_by(DispatchCheck.id.desc()).limit(1)).first()


def dispatch(s: Session, order: Order, group_id: str) -> str:
    """check: the federation looks next. fixing: the batch is back with the leader. ok: it may go to the buyer."""
    lot = sum(h.passed for h in _handed(s, order, group_id).values())
    if not order.checked or (last := last_check(s, order, group_id)) is None:
        return "check" if order.checked and lot else "ok"
    if not last.ok:
        return "fixing" if not last.fixed_at else "check" if lot else "ok"
    return "ok" if last.lot == lot else "check"  # counted again since


def check_dispatch(s: Session, order: Order, group_id: str, looked_at: int, faulty: dict[str, int], note: str | None, actor: str) -> DispatchCheck:
    """The federation looks at some of the pieces. Faulty ones, by the label on the bundle, are set aside in either case."""
    lock_order(s, order)
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only the order's federation can check a group's pieces before they are sent")
    if order.status != OrderStatus.IN_PRODUCTION:
        raise WorkflowError(f"order is {order.status}")
    if moves.delivered(s, order, group_id):
        raise WorkflowError("the group has delivered")
    hs = _handed(s, order, group_id)
    working = s.scalars(select(Assignment.member_id).join(Member).where(
        Assignment.order_id == order.id, Member.group_id == group_id, Assignment.accepted > 0)).all()
    if not hs or set(working) - set(hs):
        raise WorkflowError("wait until every member has handed in")
    state = dispatch(s, order, group_id)
    if state != "check":
        raise WorkflowError("the leader is still going through the pieces you sent back" if state == "fixing" else "these pieces have been checked")
    lot = sum(h.passed for h in hs.values())
    if not (fewest := to_look_at(lot)) <= looked_at <= lot:
        raise WorkflowError(f"look at {fewest} to {lot} pieces")
    faulty = {k: n for k, n in faulty.items() if n}
    if any(k not in hs or not 0 < n <= hs[k].passed for k, n in faulty.items()) or sum(faulty.values()) > looked_at:
        raise WorkflowError("write the faulty pieces against the member on the bundle's label, no more than she handed in")
    bad = sum(faulty.values())
    ok, note = bad <= allowed(looked_at), re.sub(r"\s+", " ", note or "").strip()[:500] or None
    if bad and not note:
        raise WorkflowError("say what was wrong; the leader reads it")
    for k, n in faulty.items():
        hs[k].passed -= n
    c = DispatchCheck(order_id=order.id, group_id=group_id, looked_at=looked_at, faulty=faulty, ok=ok, lot=lot - bad, note=note, checked_by=actor)
    s.add(c)
    s.flush()
    record(s, "dispatch.checked", actor, {"order": order.id, "group": group_id, "looked_at": looked_at, "faulty": faulty, "ok": ok, "lot": c.lot})
    return c


def fixed(s: Session, order: Order, group_id: str, leader: str) -> DispatchCheck:
    """The leader has gone through the whole batch again and counted the mended pieces in."""
    lock_order(s, order)
    if s.get(Group, group_id).leader_id != leader:
        raise WorkflowError("only the group's leader can do this")
    c = last_check(s, order, group_id)
    if dispatch(s, order, group_id) != "fixing" or c is None:
        raise WorkflowError("nothing was sent back to your group")
    c.fixed_at = now()
    record(s, "dispatch.fixed", leader, {"order": order.id, "group": group_id})
    return c


def label(order: Order, member_id: str) -> str:
    """What the label on her bundle says. A buyer can read it out; only the federation knows whose it is."""
    group, _, member = member_id.rpartition("-")
    return f"{order.id}-{group.rpartition('-')[2]}-{member}"


def dispatch_view(s: Session, order: Order, group_id: str) -> dict | None:
    if not order.checked:
        return None
    hs, c = _handed(s, order, group_id), last_check(s, order, group_id)
    lot = sum(h.passed for h in hs.values())
    return {"state": dispatch(s, order, group_id), "lot": lot, "look_at": to_look_at(lot),
            "last": None if c is None else {"looked_at": c.looked_at, "faulty": sum(c.faulty.values()), "ok": c.ok, "note": c.note,
                                            "whose": [{"name": s.get(Member, k).name, "pieces": n} for k, n in c.faulty.items()]}}


def bundles(s: Session, order: Order, group_id: str) -> list[dict]:
    return [{"member": k, "name": s.get(Member, k).name, "label": label(order, k), "passed": h.passed}
            for k, h in _handed(s, order, group_id).items() if h.passed or h.handed_in]


# ---- the buyer ----

def proof(s: Session, ids: list[int]) -> dict | None:
    """For the buyer's pages: how much has been checked, in counts only."""
    if not s.scalar(select(func.count()).select_from(Order).where(Order.id.in_(ids), Order.checked)):
        return None
    first = s.scalar(select(func.count(func.distinct(QualityCheck.member_id))).where(
        QualityCheck.order_id.in_(ids), QualityCheck.decision == QualityDecision.PASS))
    seen = list(s.scalars(select(DispatchCheck).where(DispatchCheck.order_id.in_(ids))))
    return {"first_pieces": first, "looked_at": sum(c.looked_at for c in seen), "set_aside": sum(sum(c.faulty.values()) for c in seen)}


def can_report(s: Session, order: Order, today: date) -> bool:
    """From when the first pieces go out until the days agreed in the terms have passed since the last receipt."""
    fam = family.rounds(s, order)
    days = list(s.scalars(select(Delivery.day).where(Delivery.order_id.in_([o.id for o in fam]))))
    on_the_way = any(c.ok for c in s.scalars(select(DispatchCheck).where(DispatchCheck.order_id == fam[-1].id)))
    if on_the_way and fam[-1].status == OrderStatus.IN_PRODUCTION:
        return True
    req = briefing.buyers_request(s, order)
    keep = briefing.sheet_of(req).get("defect_days", 7) if req is not None else 7
    return bool(days) and (fam[-1].status == OrderStatus.IN_PRODUCTION or today <= max(days) + timedelta(days=keep))


def report(s: Session, order: Order, pieces: int, reason: str, label_: str | None, photo: str | None, today: date) -> BuyerReport:
    order = family.root(s, order)
    lock_order(s, order)
    if not can_report(s, order, today):
        raise WorkflowError("problems can be reported once pieces have been sent, for the days agreed in your terms; after that, call the federation")
    if len([r for r in reports(s, order) if r.answered_at is None]) >= OPEN_REPORTS:
        raise WorkflowError("the federation has several of your reports to answer first; please call them")
    if not 0 < pieces <= order.quantity:
        raise WorkflowError("write how many pieces have the problem")
    if not (reason := re.sub(r"\s+", " ", reason or "").strip()[:300]):
        raise WorkflowError("say what is wrong with them")
    r = BuyerReport(order_id=order.id, pieces=pieces, reason=reason, label=re.sub(r"\s+", " ", label_ or "").strip()[:60] or None, photo=photo)
    s.add(r)
    s.flush()
    record(s, "buyer.reported", "buyer", {"order": order.id, "report": r.id, "pieces": pieces})
    return r


def reports(s: Session, order: Order) -> list[BuyerReport]:
    return list(s.scalars(select(BuyerReport).where(BuyerReport.order_id == (order.parent_id or order.id)).order_by(BuyerReport.id)))


def answer(s: Session, order: Order, report_id: int, text: str, actor: str) -> BuyerReport:
    lock_order(s, family.root(s, order))
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only the order's federation can answer")
    r = s.get(BuyerReport, report_id)
    if r is None or r.order_id != (order.parent_id or order.id):
        raise WorkflowError("unknown report")
    if not (text := re.sub(r"\s+", " ", text or "").strip()[:500]):
        raise WorkflowError("write an answer; the buyer reads it")
    r.answer, r.answered_at = text, now()
    record(s, "buyer.answered", actor, {"order": r.order_id, "report": r.id})
    return r


def reports_out(s: Session, order: Order) -> list[dict]:
    return [{"id": r.id, "pieces": r.pieces, "reason": r.reason, "label": r.label, "photo": r.photo is not None, "at": r.at,
             "answer": r.answer} for r in reports(s, order)]


def whose(s: Session, order: Order, text: str | None) -> str | None:
    """The member behind a label the buyer read out, for the office."""
    if not text:
        return None
    wanted = re.sub(r"\W", "", text).lower()
    for o in family.rounds(s, order):
        for k in s.scalars(select(Handover.member_id).where(Handover.order_id == o.id)):
            if re.sub(r"\W", "", label(o, k)).lower() == wanted:
                m = s.get(Member, k)
                return f"{m.name}, {m.group.name}"
    return None
