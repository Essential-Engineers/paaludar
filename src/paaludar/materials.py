"""Material for an order: the federation buys it for every group, so all of them work from the same cloth.

The office bearer lists what a piece needs, buys it once the buyer has approved the sample, checks it
against that sample, and sends each group its part. A leader counts what arrives. Her group can't
start until it has enough good material for its pieces. She hands it out and sends back what is left.
"""

import re
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import briefing
from .core.money import BP, ceil_div, format_inr
from .models import (Assignment, Group, GroupShare, Handover, Material, MaterialMove, Member, Order, OrderStatus)
from .services import WorkflowError, going, lock_order, now, record

UNITS = ("metre", "piece", "gram", "kilogram", "reel", "litre", "sheet", "packet")
SCALE = 1000  # per_piece is in thousandths of a unit
MOST = 10_000_000
AT_WORK = (OrderStatus.SPLIT_APPROVED, OrderStatus.IN_PRODUCTION)


def of(s: Session, order: Order) -> list[Material]:
    return list(s.scalars(select(Material).where(Material.order_id == order.id).order_by(Material.id)))


def moves(s: Session, order: Order) -> dict[int, list[MaterialMove]]:
    out: dict[int, list[MaterialMove]] = defaultdict(list)
    for m in s.scalars(select(MaterialMove).join(Material).where(Material.order_id == order.id).order_by(MaterialMove.id)):
        out[m.material_id].append(m)
    return out


# ---- the sums ----

def targets(s: Session, order: Order) -> dict[str, int]:
    """Pieces each group has to cut: its share and the extra for expected rejects, or what its members agreed to if that is more."""
    agreed = dict(s.execute(select(Member.group_id, func.sum(Assignment.accepted)).join(Assignment).where(
        Assignment.order_id == order.id).group_by(Member.group_id)).all())
    return {gs.group_id: max(ceil_div(gs.proposed * BP, s.get(Group, gs.group_id).pass_rate_bp), int(agreed.get(gs.group_id) or 0))
            for gs in s.scalars(select(GroupShare).where(GroupShare.order_id == order.id).order_by(GroupShare.group_id))
            if gs.proposed or agreed.get(gs.group_id)}


def least(m: Material, pieces: int) -> int:
    """Whole units that the pieces themselves use, with no waste."""
    return ceil_div(m.per_piece * pieces, SCALE)


def need(m: Material, pieces: int) -> int:
    return ceil_div(m.per_piece * pieces * (BP + m.waste_bp), SCALE * BP)


def stock(rows: list[MaterialMove]) -> int:
    """Good material with the federation."""
    return sum(r.good for r in rows if r.kind == "bought") - sum(r.amount for r in rows if r.kind == "sent") \
        + sum(r.amount for r in rows if r.kind == "returned")


def held(rows: list[MaterialMove], group_id: str) -> dict:
    mine = [r for r in rows if r.group_id == group_id]
    total = {k: sum(r.amount for r in mine if r.kind == k) for k in ("sent", "handed", "faulty", "returned")}
    good = sum(r.good or 0 for r in mine if r.kind == "sent") - total["faulty"]
    return total | {"good": good, "coming": sum(r.amount for r in mine if r.kind == "sent" and r.answered_at is None),
                    "left": good - total["returned"]}


def holds(s: Session, order: Order, group_id: str) -> str | None:
    """Why this group can't start yet, or None."""
    if not order.checked:
        return None
    items = of(s, order)
    if not items:
        return "the federation has not listed the material yet"
    log, pieces = moves(s, order), targets(s, order).get(group_id, 0)
    for m in items:
        h = held(log[m.id], group_id)
        if h["good"] < least(m, pieces):
            return f"confirm the {m.name.lower()} that was sent to you first" if h["coming"] else f"the group does not have enough {m.name.lower()} yet"
    return None


def coming(s: Session, order: Order, group_id: str) -> bool:
    """Something is on its way, so the next step is the leader's."""
    return any(held(rows, group_id)["coming"] for rows in moves(s, order).values())


# ---- the federation ----

def _office(order: Order, actor: str) -> None:
    if not actor.startswith(f"{order.federation_id}:"):
        raise WorkflowError("only the order's federation can do this")
    if not order.checked:
        raise WorkflowError("this order began before material was kept here")


def _item(s: Session, order: Order, material_id: int) -> Material:
    m = s.get(Material, material_id)
    if m is None or m.order_id != order.id:
        raise WorkflowError("unknown material")
    return m


def _amount(n: int) -> int:
    if not 0 < n <= MOST:
        raise WorkflowError("write an amount above zero")
    return n


def _line(v: str | None, most: int = 200) -> str | None:
    return re.sub(r"\s+", " ", v or "").strip()[:most] or None


def _to_buy_for(s: Session, order: Order) -> None:
    if order.status not in AT_WORK:
        raise WorkflowError("approve the split first: the groups' numbers decide how much to buy")
    going(order)
    if briefing.request_of(s, order) is not None and briefing.approved(s, order) is None:
        raise WorkflowError("wait until the buyer approves the sample: the material must match it")


def add(s: Session, order: Order, name: str, unit: str, per_piece: int, waste_bp: int, actor: str) -> Material:
    lock_order(s, order)
    _office(order, actor)
    if order.status not in (OrderStatus.COSTED, OrderStatus.SPLIT_PROPOSED, *AT_WORK):
        raise WorkflowError(f"order is {order.status}")
    going(order)
    if not (name := _line(name, 80)):
        raise WorkflowError("say what the material is")
    if unit not in UNITS:
        raise WorkflowError(f"the unit must be one of {', '.join(UNITS)}")
    if not 0 < per_piece <= MOST or not 0 <= waste_bp <= 5000:
        raise WorkflowError("write how much one piece takes, and 0 to 50% for waste")
    if any(m.name.lower() == name.lower() for m in of(s, order)):
        raise WorkflowError(f"{name} is already listed")
    m = Material(order_id=order.id, name=name, unit=unit, per_piece=per_piece, waste_bp=waste_bp, added_by=actor)
    s.add(m)
    s.flush()
    record(s, "material.listed", actor, {"order": order.id, "material": m.id, "name": name, "unit": unit, "per_piece": per_piece,
                                         "waste_bp": waste_bp})
    return m


def remove(s: Session, order: Order, material_id: int, actor: str) -> None:
    """Listed by mistake. Once some has been bought it stays."""
    lock_order(s, order)
    _office(order, actor)
    m = _item(s, order, material_id)
    if moves(s, order)[m.id]:
        raise WorkflowError(f"some {m.name.lower()} has been bought already")
    record(s, "material.removed", actor, {"order": order.id, "material": m.id, "name": m.name})
    s.delete(m)
    s.flush()


def _move(s: Session, order: Order, m: Material, kind: str, actor: str, amount: int, **kw) -> MaterialMove:
    r = MaterialMove(material_id=m.id, kind=kind, amount=amount, actor=actor, **kw)
    s.add(r)
    s.flush()
    record(s, f"material.{kind}", actor, {"order": order.id, "material": m.id, "name": m.name, "unit": m.unit, "amount": amount, "move": r.id}
           | {k: v for k, v in (("group", r.group_id), ("member", r.member_id), ("good", r.good), ("cost", r.cost)) if v is not None})
    return r


def buy(s: Session, order: Order, material_id: int, amount: int, good: int, cost: int, supplier: str, actor: str) -> MaterialMove:
    """A delivery from a supplier, after someone has held it against the approved sample. Only `good` counts as stock."""
    lock_order(s, order)
    _office(order, actor)
    _to_buy_for(s, order)
    m = _item(s, order, material_id)
    if not 0 <= good <= _amount(amount):
        raise WorkflowError("what matches the sample can't be more than what arrived")
    if cost < 0:
        raise WorkflowError("the cost can't be negative")
    if not (supplier := _line(supplier)):
        raise WorkflowError("write who it came from")
    return _move(s, order, m, "bought", actor, amount, good=good, cost=cost, note=supplier)


def send(s: Session, order: Order, group_id: str, amounts: dict[int, int], actor: str) -> list[MaterialMove]:
    lock_order(s, order)
    _office(order, actor)
    _to_buy_for(s, order)
    if group_id not in targets(s, order):
        raise WorkflowError("that group has no share in this order")
    log, out = moves(s, order), []
    for mid, n in amounts.items():
        if not n:
            continue
        m = _item(s, order, mid)
        if _amount(n) > (have := stock(log[m.id])):
            raise WorkflowError(f"you have {have} {plural(m.unit, have)} of {m.name.lower()}, not {n}")
        out.append(_move(s, order, m, "sent", actor, n, group_id=group_id))
    if not out:
        raise WorkflowError("write how much you are sending")
    return out


# ---- the leader ----

def _hers(s: Session, order: Order, group_id: str, leader: str) -> Group:
    g = s.get(Group, group_id)
    if g is None or g.leader_id != leader:
        raise WorkflowError("only the group's leader can do this")
    return g


def receive(s: Session, order: Order, move_id: int, good: int, note: str | None, leader: str) -> MaterialMove:
    """The leader counts what came. Less than was sent, or some of it faulty: she says so, and the federation sends more."""
    lock_order(s, order)
    r = s.get(MaterialMove, move_id)
    if r is None or r.kind != "sent" or r.material.order_id != order.id:
        raise WorkflowError("unknown delivery of material")
    _hers(s, order, r.group_id, leader)
    s.refresh(r)
    if r.answered_at is not None:
        raise WorkflowError("you have already answered about this")
    if not 0 <= good <= r.amount:
        raise WorkflowError(f"{r.amount} were sent; the good part can't be more")
    note = _line(note, 300)
    if good < r.amount and not note:
        raise WorkflowError("say what was missing or wrong")
    r.good, r.answered_at, r.note = good, now(), note
    record(s, "material.received", leader, {"order": order.id, "group": r.group_id, "material": r.material_id, "name": r.material.name,
                                            "unit": r.material.unit, "amount": r.amount, "good": good, "move": r.id})
    return r


def report_faulty(s: Session, order: Order, group_id: str, material_id: int, amount: int, note: str, leader: str) -> MaterialMove:
    """Found only when the work had begun."""
    lock_order(s, order)
    _hers(s, order, group_id, leader)
    going(order)
    m = _item(s, order, material_id)
    if _amount(amount) > (left := held(moves(s, order)[m.id], group_id)["left"]):
        raise WorkflowError(f"your group has {left} {plural(m.unit, left)} of it")
    if not (note := _line(note, 300)):
        raise WorkflowError("say what is wrong with it")
    return _move(s, order, m, "faulty", leader, amount, group_id=group_id, note=note)


def hand_out(s: Session, order: Order, group_id: str, material_id: int, numbers: dict[str, int], leader: str) -> int:
    """`numbers`: what each member has in all. Only the difference is written down."""
    lock_order(s, order)
    g = _hers(s, order, group_id, leader)
    m = _item(s, order, material_id)
    rows = [r for r in moves(s, order)[m.id] if r.group_id == group_id]
    has = {x.id: sum(r.amount for r in rows if r.kind == "handed" and r.member_id == x.id) for x in g.members}
    if not set(numbers) <= set(has) or any(not 0 <= n <= MOST for n in numbers.values()):
        raise WorkflowError("write a number for each member of the group")
    total = sum((has | numbers).values())
    if total > (left := held(rows, group_id)["left"]):
        raise WorkflowError(f"that is {total} {plural(m.unit, total)}; your group has {left}")
    for k, n in numbers.items():
        if n != has[k]:
            _move(s, order, m, "handed", leader, n - has[k], group_id=group_id, member_id=k)
    return total


def give_back(s: Session, order: Order, group_id: str, material_id: int, amount: int, leader: str) -> MaterialMove:
    lock_order(s, order)
    _hers(s, order, group_id, leader)
    m = _item(s, order, material_id)
    if _amount(amount) > (left := held(moves(s, order)[m.id], group_id)["left"]):
        raise WorkflowError(f"your group was given {left} {plural(m.unit, left)} that it can send back")
    return _move(s, order, m, "returned", leader, amount, group_id=group_id)


def plural(unit: str, n: int) -> str:
    return unit if n == 1 else unit + "s"


# ---- what the screens show ----

def spent(s: Session, order: Order) -> int:
    return int(s.scalar(select(func.coalesce(func.sum(MaterialMove.cost), 0)).join(Material).where(Material.order_id == order.id)))


def _used(s: Session, order: Order) -> dict[str, int]:
    """Pieces cut by each group, once they have been handed in."""
    return {g: int(n) for g, n in s.execute(select(Member.group_id, func.sum(Handover.handed_in)).join(Handover).where(
        Handover.order_id == order.id).group_by(Member.group_id)).all()}


def federation_view(s: Session, order: Order) -> dict | None:
    if not order.checked:
        return None
    items, log, want = of(s, order), moves(s, order), targets(s, order)
    going_on = order.cancelled_at is None and order.status in AT_WORK
    everyone = {gid: s.get(Group, gid).name for gid in sorted(want | {r.group_id: 0 for rows in log.values() for r in rows if r.group_id})}
    cut = sum(want.values()) + (ceil_div(order.reserve * BP, 9000) if order.reserve else 0)
    out = []
    for m in items:
        rows = log[m.id]
        groups = []
        for gid, name in everyone.items():
            h, pieces = held(rows, gid), want.get(gid, 0)
            short = max(least(m, pieces) - h["good"] - h["coming"], 0) if going_on else 0
            suggest = max(need(m, pieces) - h["good"] - h["coming"], 0) if short else 0
            problem = next((r for r in reversed(rows) if r.group_id == gid and r.note and (
                r.kind == "faulty" or (r.kind == "sent" and r.answered_at))), None)
            groups.append({"id": gid, "name": name, "need": need(m, pieces), "short": short, "suggest": suggest,
                           "problem": problem and problem.note} | {k: h[k] for k in ("sent", "good", "coming", "returned")})
        bought = [r for r in rows if r.kind == "bought"]
        # each group gets whole units, so together they can take more than the pieces alone work out to
        have, total = stock(rows), max(need(m, cut), sum(need(m, k) for k in want.values()))
        must = max(least(m, cut), sum(least(m, k) for k in want.values()))
        got = sum(r.good for r in bought)
        lost = sum(r.amount - (r.good or 0) for r in rows if r.kind == "sent" and r.answered_at) + sum(r.amount for r in rows if r.kind == "faulty")
        out.append({"id": m.id, "name": m.name, "unit": m.unit, "per_piece": m.per_piece, "waste_bp": m.waste_bp, "need": total, "stock": have,
                    "to_buy": max(total - got + lost, 0) if going_on else 0, "short": got - lost < must, "groups": groups,
                    "bought": [{"amount": r.amount, "good": r.good, "cost": r.cost, "supplier": r.note, "at": r.at} for r in bought]})
    waits = briefing.request_of(s, order) is not None and briefing.approved(s, order) is None
    ready = going_on and not waits
    return {"items": out, "units": UNITS, "pieces": cut, "spent": spent(s, order), "planned": order.material_per_piece * cut,
            "can_buy": ready, "waits": waits and going_on,
            "list_it": ready and not items, "buy": ready and any(x["to_buy"] and x["short"] for x in out),
            "send": [gid for gid in want if ready and any(g["id"] == gid and g["short"] and x["stock"] for x in out for g in x["groups"])]}


def leader_view(s: Session, order: Order, group_id: str) -> dict | None:
    if not order.checked:
        return None
    log, pieces, cut = moves(s, order), targets(s, order).get(group_id, 0), _used(s, order).get(group_id)
    agreed = {a.member_id: a.accepted or 0 for a in s.scalars(select(Assignment).join(Member).where(
        Assignment.order_id == order.id, Member.group_id == group_id, Assignment.accepted > 0))}
    items = []
    for m in of(s, order):
        rows = [r for r in log[m.id] if r.group_id == group_id]
        h = held(rows, group_id)
        with_her = defaultdict(int)
        for r in rows:
            if r.kind == "handed":
                with_her[r.member_id] += r.amount
        # Each member's own part, waste included, as far as the group's material goes.
        plan, left = {}, h["left"]
        for k, n in agreed.items():
            plan[k] = min(need(m, n), left)
            left -= plan[k]
        items.append({"id": m.id, "name": m.name, "unit": m.unit, "need": need(m, pieces), "members": dict(with_her), "suggest": plan,
                      "expect_left": None if cut is None else max(h["left"] - need(m, cut), 0),
                      "arriving": [{"id": r.id, "amount": r.amount, "at": r.at} for r in rows if r.kind == "sent" and r.answered_at is None]}
                     | {k: h[k] for k in ("good", "handed", "faulty", "returned", "left")})
    return {"items": items, "enough": holds(s, order, group_id) is None}


def text(amount: int, unit: str, name: str) -> str:
    return f"{format_inr(amount * 100)} {plural(unit, amount)} of {name.lower()}"
