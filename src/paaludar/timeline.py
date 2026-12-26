"""What happened today on an order, as plain sentences, from the event log.

Only the kinds listed in SENTENCES are shown; every other kind (sign-ins, accounts, PINs, calls
being placed, buyer links, intake) is left out. No payload is returned, only the sentence written
from it, so account numbers, UPI ids, payment references, tokens and absence reasons never leave the
server. "Today" is the India date the event was logged on.

The federation's feed covers the whole order. A group's feed (the leader's) covers only events
about that group or its members, plus the buyer's sample, which every leader checks against.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import materials
from .core.money import format_inr
from .core.schedule import IST as INDIA
from .models import Event, Group, Member, Order, Payout, QualityCheck, Transfer

ORDER_WIDE = {"order.created", "order.costed", "order.split_proposed", "order.split_approved",
              "order.buyer_payment", "order.partial", "order.delivered", "reserve.offered", "reserve.withdrawn",
              "sample.sent", "sample.changes", "sample.extra_asked", "sample.extra_agreed", "order.next_round", "order.buyer_refund",
              "material.listed", "material.bought", "buyer.reported", "buyer.answered"}
FOR_EVERY_GROUP = {"quality.sample_set", "sample.approved", "order.cancelled", "order.ended"}


def _n(x: int) -> str:
    return format_inr(int(x) * 100)


def _rs(paise: int) -> str:
    return "₹" + format_inr(int(paise))


def _stuff(p: dict) -> str:
    return materials.text(p["amount"], p["unit"], p["name"])


def _names(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _members(k: int) -> str:
    return "one member" if k == 1 else f"{k} members"


def _groups(k: int) -> str:
    return "1 group" if k == 1 else f"{k} groups"


@dataclass
class _Ctx:
    order: Order
    groups: dict[str, str]  # id -> name
    members: dict[str, tuple[str, str]]  # id -> (name, group id)
    payouts: dict[int, str]  # payout id -> group id
    checks: dict[int, str]  # quality check id -> member id
    transfers: dict[int, str]  # transfer id -> member offered the work

    def name(self, member: str | None) -> str:
        return self.members[member][0] if member in self.members else "A member"

    def group_name(self, gid: str | None) -> str:
        return self.groups.get(gid, "A group")


def _context(s: Session, order: Order) -> _Ctx:
    gids = [gs.group_id for gs in order.shares]
    groups = {g.id: g.name for g in s.scalars(select(Group).where(Group.id.in_(gids)))}
    members = {m.id: (m.name, m.group_id) for m in s.scalars(select(Member).where(Member.group_id.in_(gids)))}
    payouts = dict(s.execute(select(Payout.id, Payout.group_id).where(Payout.order_id == order.id)).all())
    checks = dict(s.execute(select(QualityCheck.id, QualityCheck.member_id).where(QualityCheck.order_id == order.id)).all())
    transfers = dict(s.execute(select(Transfer.id, Transfer.to_member).where(Transfer.order_id == order.id)).all())
    return _Ctx(order, groups, members, payouts, checks, transfers)


def _about(c: _Ctx, e: Event) -> tuple[bool, str | None, str | None]:
    """Whether the event is about this order, and the group and member it is about."""
    p = e.payload
    on_order = p.get("order") == c.order.id or p.get("payout") in c.payouts
    member = p.get("member")
    if member is None and e.kind == "quality.decided":
        member = c.checks.get(p.get("check"))
    if member is None and e.kind in ("transfer.lapsed", "reserve.lapsed"):
        member = c.transfers.get(p.get("transfer"))
    if member is None and p.get("actor") in c.members:
        member = p["actor"]
    group = p.get("group") or c.payouts.get(p.get("payout")) or (c.members[member][1] if member in c.members else None)
    return on_order, group, member


# ---- one sentence per event ----

def _order_status(c, e, p):
    if e.kind == "order.delivered":
        return "The buyer has accepted the whole order."
    return f"Every group is done. The buyer accepted {_n(p['accepted'])}; {_n(p['outstanding'])} pieces are still short."


def _payment_outcome(c, e, p):
    who = "the group fund" if p.get("group_fund") else c.name(p.get("member"))
    if p.get("status") == "processed":
        return f"{_rs(p['amount'])} was paid to {who}."
    if p.get("status") == "failed":
        return f"The payment to {who} did not go through."
    return None


def _advance_outcome(c, e, p):
    g = c.group_name(p.get("group"))
    if p.get("status") == "processed":
        return f"The advance of {_rs(p['amount'])} was paid to {g}'s account."
    if p.get("status") == "failed":
        return f"The advance to {g} did not go through."
    return None


SENTENCES = {
    "order.created": lambda c, e, p: f"The order was entered: {_n(p['quantity'])} pieces of {p['product']} for {p['buyer']}.",
    "order.costed": lambda c, e, p: (f"The order was costed at {_rs(p['cost_per_piece'])} a piece; "
                                     f"the buyer pays {_rs(p['buyer_price_per_piece'])}."),
    "order.split_proposed": lambda c, e, p: "Paaludar split the order across " + _groups(sum(1 for n in p["shares"].values() if n)) + ".",
    "order.split_approved": lambda c, e, p: "The federation approved the split across groups.",
    "order.buyer_payment": lambda c, e, p: f"The buyer's payment of {_rs(p['amount'])} was recorded.",
    "order.next_round": lambda c, e, p: f"Another round was opened for the {_n(p['quantity'])} missing pieces.",
    "order.cancelled": lambda c, e, p: f"The order was cancelled{' by the buyer' if p['by'] == 'buyer' else ' by the federation'}.",
    "order.ended": lambda c, e, p: f"The cancelled order is settled: the buyer accepted {_n(p['accepted'])} pieces.",
    "order.buyer_refund": lambda c, e, p: f"A refund of {_rs(p['amount'])} to the buyer was recorded.",
    "order.partial": _order_status,
    "order.delivered": _order_status,
    "order.buyer_deduction": lambda c, e, p: f"The buyer held back {_rs(p['amount'])} for {c.group_name(p['group'])}.",
    "reserve.offered": lambda c, e, p: f"Reserve work was offered to {_members(len(p['offers']))} ahead of schedule.",
    "reserve.withdrawn": lambda c, e, p: f"Unanswered reserve offers for {_n(p['pieces'])} pieces were withdrawn.",
    "reserve.accepted": lambda c, e, p: f"{c.name(p.get('actor'))} took on {_n(p['pieces'])} pieces from the reserve.",
    "reserve.declined": lambda c, e, p: f"{c.name(p.get('actor'))} said no to reserve work.",
    "reserve.lapsed": lambda c, e, p: f"An offer of reserve work to {c.name(c.transfers.get(p['transfer']))} lapsed.",
    "group.split_proposed": lambda c, e, p: (f"{c.group_name(p['group'])}'s share of {_n(p['target'])} pieces was "
                                             f"split among {_members(len(p['shares']))}."),
    "group.split_adjusted": lambda c, e, p: f"Members' numbers in {c.group_name(p['group'])} were changed.",
    "absence": lambda c, e, p: (f"{c.name(p['member'])} will be away from {date.fromisoformat(p['start']):%-d %B}"
                                f" for {'a day' if p['days'] == 1 else str(p['days']) + ' days'}."),
    "moves.offered": lambda c, e, p: f"{_members(len(p['offers'])).capitalize()} {'was' if len(p['offers']) == 1 else 'were'} asked to take {_n(p['pieces'])} of {c.name(p['from'])}'s pieces.",
    "moves.given_back": lambda c, e, p: f"{c.group_name(p['group'])} gave {_n(p['pieces'])} pieces back to the federation.",
    "member.freed": lambda c, e, p: f"{c.name(p['member'])} could not be reached, so her {_n(p['pieces'])} pieces were offered to others.",
    "transfer.accepted": lambda c, e, p: f"{c.name(p.get('to'))} took on {_n(p['pieces'])} more pieces.",
    "transfer.declined": lambda c, e, p: f"{c.name(p.get('actor'))} said no to extra work.",
    "transfer.lapsed": lambda c, e, p: f"An offer of extra work to {c.name(c.transfers.get(p['transfer']))} lapsed.",
    "quality.sample_set": lambda c, e, p: "A photo of the buyer's sample was uploaded.",
    "sample.sent": lambda c, e, p: "A sample was sent to the buyer." if p["round"] == 1 else f"Sample {p['round']} was sent to the buyer.",
    "sample.approved": lambda c, e, p: "The buyer approved the sample.",
    "sample.extra_asked": lambda c, e, p: "The buyer was asked to agree to an extra sample.",
    "sample.extra_agreed": lambda c, e, p: "The buyer agreed to an extra sample.",
    "sample.changes": lambda c, e, p: "The buyer asked for changes to the sample.",
    "sample.copy_sent": lambda c, e, p: f"A copy of the sample was sent to {c.group_name(p['group'])}.",
    "sample.copy_received": lambda c, e, p: f"{c.group_name(p['group'])}'s leader has the sample.",
    "order.understood": lambda c, e, p: f"{c.group_name(p['group'])}'s leader confirmed she has understood the order.",
    "order.question": lambda c, e, p: f"{c.group_name(p['group'])}'s leader asked a question about the order.",
    "order.answered": lambda c, e, p: f"The federation answered {c.group_name(p['group'])}'s question.",
    "quality.photo": lambda c, e, p: f"A photo of {c.name(p.get('actor'))}'s piece was added for checking.",
    "quality.decided": lambda c, e, p: (f"{c.name(c.checks.get(p['check']))}'s piece "
                                        + ("passed the check." if p["decision"] == "pass" else "was sent back for rework.")),
    "quality.checked": lambda c, e, p: (f"{c.name(p['member'])}'s first piece " if p["kind"] == "first" else
                                        f"{_n(p['pieces'])} of {c.name(p['member'])}'s pieces were looked at midway and ") + (
        ("passed the check." if p["kind"] == "first" else "passed.") if p["decision"] == "pass" else
        "was sent back for rework." if p["kind"] == "first" else f"{_n(p['faulty'])} went back for rework."),
    "material.listed": lambda c, e, p: f"{p['name']} was put on the material list.",
    "material.bought": lambda c, e, p: f"The federation bought {_stuff(p)}" + ("." if p["good"] == p["amount"] else f"; {_n(p['good'])} matched the sample."),
    "material.sent": lambda c, e, p: f"The federation sent {c.group_name(p['group'])} {_stuff(p)}.",
    "material.received": lambda c, e, p: f"{c.group_name(p['group'])} received {_n(p['good'])} good of {_stuff(p)}.",
    "material.faulty": lambda c, e, p: f"{c.group_name(p['group'])} found a fault in {_stuff(p)}.",
    "material.returned": lambda c, e, p: f"{c.group_name(p['group'])} sent back {_stuff(p)}.",
    "dispatch.checked": lambda c, e, p: f"The federation looked at {_n(p['looked_at'])} of {c.group_name(p['group'])}'s pieces: " + (
        "good to send." if p["ok"] else f"{_n(sum(p['faulty'].values()))} had faults, so the batch went back."),
    "dispatch.fixed": lambda c, e, p: f"{c.group_name(p['group'])} went through its pieces again.",
    "buyer.reported": lambda c, e, p: f"The buyer reported a problem with {_n(p['pieces'])} {'piece' if p['pieces'] == 1 else 'pieces'}.",
    "buyer.answered": lambda c, e, p: "The federation answered the buyer's report.",
    "delivery.handover": lambda c, e, p: (f"{c.name(p['member'])} handed in {_n(p['handed_in'])} pieces; "
                                          f"{_n(p['passed'])} passed."),
    "delivery.received": lambda c, e, p: (f"The buyer's receipt for {c.group_name(p['group'])}: "
                                          f"{_n(p['accepted'])} of {_n(p['sent'])} accepted."),
    "delivery.closed": lambda c, e, p: f"{c.group_name(p['group'])}'s delivery was closed.",
    "payout.prepared": lambda c, e, p: (f"{c.group_name(p['group'])}'s pay was worked out: {_rs(p['labour_pool'])} "
                                        f"for members and {_rs(p['group_fund'])} to the group fund."),
    "payout.vote_opened": lambda c, e, p: f"The pay vote started in {c.group_name(p['group'])}.",
    "payout.reopened": lambda c, e, p: f"{c.group_name(p['group'])}'s pay was worked out again; the vote starts over when the leader opens it.",
    "payout.approved": lambda c, e, p: (f"{c.group_name(c.payouts[p['payout']])}'s members approved the pay, "
                                        f"{p['approvals']} of {p['eligible']}."),
    "payout.dispute_resolved": lambda c, e, p: f"{c.name(p['member'])}'s dispute about her pay was settled.",
    "payout.paid": lambda c, e, p: f"{c.group_name(c.payouts[p['payout']])}'s pay went out to {_members(p['members'])}.",
    "payout.transfer": _payment_outcome,
    "advance.offered": lambda c, e, p: f"{c.group_name(p['group'])} was offered an advance of {_rs(p['amount'])} for material.",
    "advance.accepted": lambda c, e, p: f"{c.group_name(p['group'])}'s leader accepted the advance.",
    "advance.declined": lambda c, e, p: f"{c.group_name(p['group'])}'s leader declined the advance.",
    "advance.transfer": _advance_outcome,
    "call.gave_up": lambda c, e, p: (f"{c.name(p['member'])} could not be reached "
                                     + ("with the morning news." if p.get("flow") == "leader" else "on her call.")),
}

# Kinds that come in many at once: one line per group, from each member's latest entry. First pieces that passed are too.
ROLLED_UP = {"member.responded", "checkin", "statement.heard", "payout.vote"}


def _rolled_up(c: _Ctx, kind: str, group: str, latest: dict[str, dict]) -> str:
    g, k = c.group_name(group), len(latest)
    if kind == "checkin":
        return f"In {g}, {_members(k)} reported {_n(sum(p['made'] for p in latest.values()))} pieces made."
    if kind == "quality.checked":
        return f"In {g}, the first pieces of {_members(k)} passed the check."
    if kind == "statement.heard":
        return f"In {g}, {_members(k)} heard their pay on a call."
    if kind == "payout.vote":
        yes = sum(1 for p in latest.values() if p["vote"] == "approve")
        no = k - yes
        return f"In {g}, {_members(k)} voted on the pay: {yes} approved" + (f", {no} disputed." if no else ".")
    full = sum(1 for p in latest.values() if p["accepted"] == p["proposed"])
    none = sum(1 for p in latest.values() if not p["accepted"])
    if full == k:
        return f"In {g}, {_members(k)} answered their numbers and " + ("said yes." if k == 1 else "all said yes.")
    if none == k:
        return f"In {g}, {_members(k)} answered their numbers and " + ("said no." if k == 1 else "all said no.")
    parts = [f"{full} said yes"] + ([f"{k - full - none} took fewer"] if k - full - none else []) + \
        ([f"{none} said no"] if none else [])
    return f"In {g}, {_members(k)} answered their numbers: {_names(parts)}."


def _when(ts: str) -> datetime:
    return datetime.fromisoformat(ts).astimezone(INDIA)


def today(s: Session, order: Order, day: date, group_id: str | None = None) -> list[dict]:
    """The day's events on the order, oldest first: {"at": "19:42", "group": id or None, "text": ...}."""
    start = datetime.combine(day, time(), INDIA).astimezone(UTC)
    rows = s.scalars(select(Event).where(Event.ts >= start.isoformat(), Event.ts < (start + timedelta(days=1)).isoformat())
                     .order_by(Event.seq)).all()
    c = _context(s, order)
    items: list[tuple[str, str | None, str]] = []
    rolled: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    rolled_at: dict[tuple[str, str], str] = {}
    payments: dict[tuple, tuple[str, Event]] = {}  # only the last attempt of each payment counts
    freed: set[str] = set()  # their pieces were freed for them: that is not an answer of theirs
    for e in rows:
        on_order, group, member = _about(c, e)
        if on_order and e.kind == "member.freed":
            freed.add(member or e.payload["member"])
        elif e.kind == "member.responded" and member in freed:
            freed.discard(member)
            continue
        if not on_order or (e.kind not in SENTENCES and e.kind not in ROLLED_UP):
            continue
        if group_id is not None and group != group_id and e.kind not in FOR_EVERY_GROUP:
            continue
        if group_id is not None and e.kind in ORDER_WIDE:
            continue
        passed_first = e.kind == "quality.checked" and e.payload["kind"] == "first" and e.payload["decision"] == "pass"
        if (e.kind in ROLLED_UP or passed_first) and group is not None and member is not None:
            rolled[(e.kind, group)][member] = e.payload
            rolled_at[(e.kind, group)] = e.ts
            continue
        if e.kind in ("payout.transfer", "advance.transfer"):
            key = (e.kind, e.payload.get("payout"), e.payload.get("member"), e.payload.get("group_fund"), group)
            payments[key] = (group, e)
            continue
        if e.kind == "delivery.handover" and group_id is None:
            rolled[("delivery.handover", group)][member] = e.payload
            rolled_at[("delivery.handover", group)] = e.ts
            continue
        if text := SENTENCES[e.kind](c, e, e.payload):
            items.append((e.ts, group, text))
    for (kind, group), latest in rolled.items():
        if kind == "delivery.handover":
            text = (f"In {c.group_name(group)}, {_members(len(latest))} handed in "
                    f"{_n(sum(p['handed_in'] for p in latest.values()))} pieces; "
                    f"{_n(sum(p['passed'] for p in latest.values()))} passed.")
        else:
            text = _rolled_up(c, kind, group, latest)
        items.append((rolled_at[(kind, group)], group, text))
    for group, e in payments.values():
        if text := SENTENCES[e.kind](c, e, e.payload):
            items.append((e.ts, group, text))
    items.sort(key=lambda x: x[0])
    return [{"at": f"{_when(ts):%H:%M}", "group": g, "text": t} for ts, g, t in items]
