"""Work already accepted on other open orders, so no group or member is promised twice (O-07).

An order counts from the moment the federation approves its split until the group's pieces are
received by the buyer. A member's part is what she accepted (or is still being asked for) less what
she has made. A group whose leader has not split its share yet owes the whole share.
"""

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Assignment, AssignmentStatus, CheckIn, Delivery, GroupShare, Handover, Member, Order, OrderStatus

OPEN = (OrderStatus.SPLIT_APPROVED, OrderStatus.IN_PRODUCTION)


@dataclass
class Busy:
    """Each entry is (working days until that order is due, pieces still to make)."""

    members: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    groups: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # shares not split among members yet
    orders: dict[str, set[int]] = field(default_factory=dict)  # which orders hold each group


def busy(s: Session, federation_id: str, today: date | None = None, besides: int | None = None) -> Busy:
    from .services import days_free

    out = Busy()
    q = select(Order).where(Order.federation_id == federation_id, Order.status.in_(OPEN),
                            Order.cancelled_at.is_(None)).order_by(Order.id)
    for o in s.scalars(q if besides is None else q.where(Order.id != besides)):
        days = days_free(o, today)
        received = set(s.scalars(select(Delivery.group_id).where(Delivery.order_id == o.id)))
        handed = set(s.scalars(select(Handover.member_id).where(Handover.order_id == o.id)))
        made = dict(s.execute(select(CheckIn.member_id, func.sum(CheckIn.made)).where(
            CheckIn.order_id == o.id).group_by(CheckIn.member_id)).all())
        split = set()
        for a, gid in s.execute(select(Assignment, Member.group_id).join(Member).where(Assignment.order_id == o.id)):
            split.add(gid)
            if gid in received or a.member_id in handed:
                continue
            # An extra offer (PROPOSED again after a yes) is counted at the offered number.
            n = a.proposed if a.status == AssignmentStatus.PROPOSED else a.accepted or 0
            if (left := n - int(made.get(a.member_id, 0))) > 0:
                out.members.setdefault(a.member_id, []).append((days, left))
                out.orders.setdefault(gid, set()).add(o.id)
        for gs in s.scalars(select(GroupShare).where(GroupShare.order_id == o.id, GroupShare.proposed > 0)):
            if gs.group_id not in split and gs.group_id not in received:
                out.groups.setdefault(gs.group_id, []).append((days, gs.proposed))
                out.orders.setdefault(gs.group_id, set()).add(o.id)
    return out
