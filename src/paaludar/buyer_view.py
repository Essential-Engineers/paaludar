"""What a buyer sees through their private tracking link: one order, read only, and only what they need.

The office bearer creates a link for an order and sends it to the buyer. The link carries a random
token; only its SHA-256 is stored, as for sign-in sessions. A revoked, expired or unknown token
finds nothing, so the page cannot tell them apart.

The view is built field by field from an explicit list (VIEW_KEYS). It never includes members, their
counts or pay, group names or villages, the federation's costs, wage, margin or price floor, the
reserve, votes, disputes or any other order. Proof that women's groups made the order is given as
counts only: how many women and how many SHGs, and the share of the order value paid to the women.
"""

import hashlib
import secrets
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import buyer_update, services, workload
from .core.money import BP
from .models import (Assignment, AssignmentStatus, BuyerDeduction, BuyerLink, BuyerPayment, Delivery, Disbursement,
                     DisbursementStatus, Federation, Group, GroupShare, Member, Order, OrderStatus, Payout)
from .services import WorkflowError, record

DEFAULT_DAYS = 90
MAX_DAYS = 365
VIEW_KEYS = {"order", "stage", "progress", "receipts", "payments", "makers", "as_of"}
STAGE = {
    OrderStatus.DRAFT: "Order received",
    OrderStatus.COSTED: "Being planned",
    OrderStatus.SPLIT_PROPOSED: "Being planned",
    OrderStatus.SPLIT_APPROVED: "Groups confirmed, starting soon",
    OrderStatus.IN_PRODUCTION: "Being made",
    OrderStatus.PARTIAL: "Delivered, some pieces outstanding",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.PAID: "Delivered",
}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create(s: Session, order: Order, actor: str, days: int = DEFAULT_DAYS) -> tuple[BuyerLink, str]:
    """A new link for this order. The token is returned once and never stored or logged."""
    if not 1 <= days <= MAX_DAYS:
        raise WorkflowError(f"a link lasts 1 to {MAX_DAYS} days")
    token = secrets.token_urlsafe(32)
    link = BuyerLink(order_id=order.id, token_hash=_hash(token), created_by=actor,
                     expires_at=datetime.now(UTC) + timedelta(days=days))
    s.add(link)
    s.flush()
    record(s, "buyer_link.created", actor, {"order": order.id, "link": link.id, "expires": link.expires_at.isoformat()})
    return link, token


def revoke(s: Session, link: BuyerLink, actor: str) -> BuyerLink:
    if link.revoked_at is None:
        link.revoked_at, link.revoked_by = datetime.now(UTC), actor
        record(s, "buyer_link.revoked", actor, {"order": link.order_id, "link": link.id})
    return link


def links(s: Session, order: Order) -> list[dict]:
    now = datetime.now(UTC)
    rows = s.scalars(select(BuyerLink).where(BuyerLink.order_id == order.id).order_by(BuyerLink.id.desc()))
    return [{"id": x.id, "created_by": x.created_by, "created_at": x.created_at, "expires_at": x.expires_at,
             "last_seen_at": x.last_seen_at, "revoked_at": x.revoked_at,
             "active": x.revoked_at is None and x.expires_at > now} for x in rows]


def resolve(s: Session, token: str) -> Order | None:
    """The order a live token opens, or None. Marks when the buyer last looked."""
    if not token or len(token) > 200:
        return None
    link = s.scalars(select(BuyerLink).where(BuyerLink.token_hash == _hash(token))).first()
    now = datetime.now(UTC)
    if link is None or link.revoked_at is not None or link.expires_at <= now:
        return None
    link.last_seen_at = now
    return s.get(Order, link.order_id)


def _paid_to_members_bp(s: Session, order: Order) -> int | None:
    """Of the order value in payouts already paid out, the share that reached the women's own
    accounts (basis points). None until a member has been paid."""
    paid = s.scalar(select(func.coalesce(func.sum(Disbursement.amount), 0)).join(Payout).where(
        Payout.order_id == order.id, Disbursement.line_id.is_not(None),
        Disbursement.status == DisbursementStatus.PROCESSED))
    if not paid:
        return None
    value = s.scalar(select(func.coalesce(func.sum(Payout.received), 0)).where(
        Payout.order_id == order.id, Payout.disbursements.any(Disbursement.status == DisbursementStatus.PROCESSED)))
    return paid * 10_000 // value if value else None


def _forecast(s: Session, order: Order, day: date) -> tuple[dict, str]:
    """The facts, and what the buyer may be told about the date:
    on_track: members have agreed to all of it and their pace covers it;
    agreeing, time_left: nobody is behind, but some pieces aren't agreed yet (members still answering, or
      pieces held back for now), and the groups at work have the days to make them;
    late: a member is behind, or the days left no longer cover what is missing."""
    f, _, behind = buyer_update._facts(s, order, day)
    if "short" not in f:
        return f, "on_track"
    delivered = set(s.scalars(select(Delivery.group_id).where(Delivery.order_id == order.id)))
    working = [gs for gs in order.shares if gs.proposed and gs.group_id not in delivered]
    made: dict[str, int] = {}
    for r in buyer_update.progress_report(s, order, day):
        made[r["group"]] = made.get(r["group"], 0) + r["made"]
    days = max(services.days_free(order, day) - 1, 0)  # today's pieces are already counted
    busy = workload.busy(s, order.federation_id, day, besides=order.id)
    can = 0
    for gs in working:
        g = s.get(Group, gs.group_id)
        can += made.get(g.id, 0) * g.pass_rate_bp // BP + services.group_cap(g, days, order.trade, busy)
    if behind or can < f.get("outstanding", order.quantity):
        return f, "late"
    answers: dict[str, set] = {}
    for gid, status in s.execute(select(Member.group_id, Assignment.status).join(Assignment).where(Assignment.order_id == order.id)):
        answers.setdefault(gid, set()).add(status)
    waiting = any(gs.group_id not in answers or AssignmentStatus.PROPOSED in answers[gs.group_id] for gs in working)
    return f, "agreeing" if waiting else "time_left"


def view(s: Session, order: Order, day: date) -> dict:
    fed = s.get(Federation, order.federation_id)
    out = {
        "as_of": day,
        "order": {"buyer": order.buyer, "product": order.product, "quantity": order.quantity, "due": order.due,
                  "price_per_piece": order.price_per_piece, "made_by": fed.name if fed else None},
        "stage": STAGE.get(order.status, "Being planned"),
        "progress": None, "receipts": [], "payments": None, "makers": None,
    }
    if order.started_on is not None and day >= order.started_on:
        f, forecast = _forecast(s, order, day)
        out["progress"] = {"made": f["made"], "delivered": f.get("delivered", 0), "accepted": f.get("accepted", 0),
                           "outstanding": f.get("outstanding", order.quantity), "forecast": forecast,
                           "short": f["short"] if forecast == "late" else None}
    deliveries = list(s.scalars(select(Delivery).where(Delivery.order_id == order.id).order_by(Delivery.day, Delivery.id)))
    out["receipts"] = [{"day": d.day, "sent": d.sent, "accepted": d.accepted, "ref": d.buyer_ref} for d in deliveries]
    accepted = sum(d.accepted for d in deliveries)
    if deliveries or order.status in (OrderStatus.IN_PRODUCTION, OrderStatus.PARTIAL, OrderStatus.DELIVERED, OrderStatus.PAID):
        paid = list(s.scalars(select(BuyerPayment).where(BuyerPayment.order_id == order.id).order_by(BuyerPayment.day, BuyerPayment.id)))
        deducted = s.scalar(select(func.coalesce(func.sum(BuyerDeduction.amount), 0)).where(BuyerDeduction.order_id == order.id))
        value, total = accepted * order.price_per_piece, sum(p.amount for p in paid)
        out["payments"] = {"for_accepted": value, "deducted": deducted, "paid": total,
                           "balance": max(value - deducted - total, 0),
                           "received": [{"day": p.day, "amount": p.amount, "ref": p.ref} for p in paid]}
    groups = s.scalar(select(func.count()).select_from(GroupShare).where(GroupShare.order_id == order.id, GroupShare.proposed > 0))
    if groups:
        women = s.scalar(select(func.count(func.distinct(Assignment.member_id))).where(
            Assignment.order_id == order.id, Assignment.accepted > 0))
        out["makers"] = {"groups": groups, "women": women, "paid_to_women_bp": _paid_to_members_bp(s, order)}
    return out
