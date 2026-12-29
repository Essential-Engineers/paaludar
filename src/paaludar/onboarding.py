"""Adding an SHG to its federation, and a member to her SHG.

IDs are the ones LokOS (NRLM's register of SHGs and their members) already gave them, so a group or
member is never entered twice. A new member starts pending: she gets no work until her PIN is set
(payouts.set_pin), because without it she can neither hear her statement nor vote. The event log
keeps IDs, trades and who added her, never her phone number or account.
"""

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from . import disbursements, trades
from .models import Federation, Group, Member
from .services import WorkflowError, record

LOKOS_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,39}$")
LANGUAGES = ("kn", "hi")
NOTICE = "2026-12"  # the consent notice she heard: change it with the words on the screen (people.tsx)
MAX_RATE = 500  # pieces a day; anything above is a typing slip


@dataclass
class NewMember:
    id: str
    name: str
    phone: str
    language: str
    trades: list[str]
    declared_rate: int
    consent: bool = False  # she heard the consent notice in her language and agreed
    upi_id: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None


def lokos_id(raw: str, what: str) -> str:
    v = (raw or "").strip().upper()
    if not LOKOS_ID.match(v):
        raise WorkflowError(f"the {what} LokOS ID must be 3 to 40 letters, digits or dashes")
    return v


def phone_key(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "91" + digits
    if len(digits) != 12 or not digits.startswith("91"):
        raise WorkflowError("enter a ten-digit phone number")
    return "+" + digits


def _text(raw: str, what: str, most: int = 80) -> str:
    v = " ".join((raw or "").split())
    if not v or len(v) > most:
        raise WorkflowError(f"enter the {what} (up to {most} characters)")
    return v


def _new_member(s: Session, group: Group, nm: NewMember, actor: str) -> Member:
    mid = lokos_id(nm.id, "member's")
    old = s.get(Member, mid)
    if old is not None and not (old.status == "left" and old.group_id == group.id):  # who left may come back
        raise WorkflowError(f"member {mid} is already in Paaludar")
    if not nm.consent:
        raise WorkflowError("read her the consent notice in her language; add her only once she agrees")
    if nm.language not in LANGUAGES:
        raise WorkflowError("her call language must be Kannada or Hindi")
    if why := trades.problem(nm.trades):
        raise WorkflowError(why)
    if not 1 <= nm.declared_rate <= MAX_RATE:
        raise WorkflowError(f"pieces a day must be between 1 and {MAX_RATE}")
    m = old or Member(id=mid, group_id=group.id)
    m.name, m.phone, m.language = _text(nm.name, "member's name"), phone_key(nm.phone), nm.language
    m.trades, m.declared_rate, m.measured_rate = list(nm.trades), nm.declared_rate, None
    m.reliability_bp, m.pin_failures, m.status = 9000, 0, "pending"
    s.add(m)
    s.flush()
    record(s, "member.added", actor, {"member": m.id, "group": group.id, "trades": m.trades,
                                      "declared_rate": m.declared_rate, "language": m.language,
                                      "consent": "heard the notice in her language and agreed", "notice": NOTICE})
    return m


def add_member(s: Session, group: Group, nm: NewMember, actor: str) -> Member:
    """Her leader adds her at the group meeting. Her first payout account, if given, takes effect at once."""
    if actor != group.leader_id:
        raise WorkflowError("only the group's leader can add its members")
    m = _new_member(s, group, nm, actor)
    if nm.upi_id or nm.bank_account:
        s.refresh(m)
        disbursements.set_account(s, m, actor, upi_id=nm.upi_id or None,
                                  bank_account=None if nm.upi_id else nm.bank_account, ifsc=nm.ifsc)
    return m


def add_group(s: Session, federation_id: str, gid: str, name: str, village: str, leader: NewMember, actor: str,
              checks_per_day: int | None = None, bank_account: str | None = None, ifsc: str | None = None) -> Group:
    """The federation adds an SHG with its leader, who is its first member. New groups get a smaller,
    safer share of their first orders (services.NEW_GROUP_ORDERS)."""
    if s.get(Federation, federation_id) is None:
        raise WorkflowError("unknown federation")
    if not actor.startswith(f"{federation_id}:") and actor != "system":
        raise WorkflowError("only an office bearer of the federation can add a group to it")
    gid = lokos_id(gid, "SHG's")
    if s.get(Group, gid) is not None:
        raise WorkflowError(f"SHG {gid} is already in Paaludar")
    if checks_per_day is not None and not 1 <= checks_per_day <= 5000:
        raise WorkflowError("pieces the leader can check a day must be between 1 and 5000")
    g = Group(id=gid, federation_id=federation_id, name=_text(name, "SHG's name"), village=_text(village, "village"),
              checks_per_day=checks_per_day, delivered_orders=0)
    s.add(g)
    s.flush()
    record(s, "group.added", actor, {"group": g.id, "federation": federation_id, "name": g.name, "village": g.village})
    m = _new_member(s, g, leader, actor)
    g.leader_id = m.id
    record(s, "group.leader_set", actor, {"group": g.id, "leader": m.id})
    if bank_account:
        disbursements.set_group_account(s, g, actor, bank_account, ifsc or "")
    s.flush()
    s.refresh(g)
    return g


def group_trades(g: Group) -> list[str]:
    """What the group can take on: the trades of its active members, most common first."""
    count: dict[str, int] = {}
    for m in g.members:
        if m.status == "active":
            for t in m.trades or []:
                count[t] = count.get(t, 0) + 1
    return sorted(count, key=lambda t: (-count[t], list(trades.TRADES).index(t) if t in trades.TRADES else 99))
