"""Tables. All money columns are integer paise; all ratios are integer basis points."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import JSON, BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Index, String, UniqueConstraint, event, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .vault import Secret, tag


class Federation(Base):
    __tablename__ = "federations"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # LokOS ID
    name: Mapped[str]
    # Where buyers look for it (requests.py). Listed only after the federation agreed to be; it can pause.
    state: Mapped[str | None]
    district: Mapped[str | None]
    serves: Mapped[list] = mapped_column(JSON, default=list, server_default=text("'[]'"))  # other districts it delivers to
    listed: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    paused: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    groups: Mapped[list["Group"]] = relationship(back_populates="federation")


class Group(Base):
    __tablename__ = "groups"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # LokOS SHG ID
    federation_id: Mapped[str] = mapped_column(ForeignKey("federations.id"))
    name: Mapped[str]
    village: Mapped[str]
    leader_id: Mapped[str | None]
    pass_rate_bp: Mapped[int] = mapped_column(default=9000)
    checks_per_day: Mapped[int | None]  # leader's checking/packing limit
    delivered_orders: Mapped[int] = mapped_column(default=0)
    bank_account: Mapped[str | None] = mapped_column(Secret)  # the group's own account; its group fund is paid here
    bank_ifsc: Mapped[str | None] = mapped_column(Secret)
    federation: Mapped[Federation] = relationship(back_populates="groups")
    members: Mapped[list["Member"]] = relationship(back_populates="group", order_by="Member.id")


class Member(Base):
    __tablename__ = "members"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # LokOS member ID
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    name: Mapped[str]
    phone: Mapped[str]
    language: Mapped[str] = mapped_column(default="kn")  # kn | hi
    upi_id: Mapped[str | None] = mapped_column(Secret)  # paid here if set, else to the bank account
    bank_account: Mapped[str | None] = mapped_column(Secret)
    bank_ifsc: Mapped[str | None] = mapped_column(Secret)
    # A replacement set by someone else (her leader) waits here until she confirms it on a call.
    pending_upi_id: Mapped[str | None] = mapped_column(Secret)
    pending_bank_account: Mapped[str | None] = mapped_column(Secret)
    pending_bank_ifsc: Mapped[str | None] = mapped_column(Secret)
    pending_by: Mapped[str | None]
    account_tag: Mapped[str | None] = mapped_column(index=True)  # vault.tag of the account above, kept by _tag_account
    pin_hash: Mapped[str | None]
    pin_set_by: Mapped[str | None]  # who set the current PIN; None for the seed
    pin_failures: Mapped[int] = mapped_column(default=0)  # wrong PINs since the last right one
    declared_rate: Mapped[int]  # pieces/day she said at onboarding, in her main trade (the first)
    measured_rate: Mapped[int | None]  # pieces/day from trial batch and real orders
    reliability_bp: Mapped[int] = mapped_column(default=9000)
    # What she can make (trades.TRADES keys). An order goes only to members whose list has its trade.
    trades: Mapped[list] = mapped_column(JSON, default=lambda: ["tailoring"], server_default=text("'[\"tailoring\"]'"))
    # pending: added, but no PIN yet, so she can neither hear her statement nor vote; she gets no work
    # until her PIN is set (payouts.set_pin makes her active)
    # leaving: she asked to stop, and is paid what she is owed first; left: her details are gone (leaving.py)
    status: Mapped[str] = mapped_column(default="active", server_default="active")
    group: Mapped[Group] = relationship(back_populates="members")


@event.listens_for(Member, "before_insert")
@event.listens_for(Member, "before_update")
def _tag_account(mapper, connection, m: Member) -> None:
    m.account_tag = tag(m.upi_id, m.bank_account, m.bank_ifsc)


class OrderStatus(StrEnum):
    DRAFT = "draft"  # fields extracted, leader still confirming
    COSTED = "costed"
    SPLIT_PROPOSED = "split_proposed"
    SPLIT_APPROVED = "split_approved"
    IN_PRODUCTION = "in_production"
    PARTIAL = "partial"  # all groups closed, but the buyer accepted fewer than ordered
    DELIVERED = "delivered"
    PAID = "paid"
    CANCELLED = "cancelled"  # ended early (family.py); finished pieces have been received and closed


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    federation_id: Mapped[str] = mapped_column(ForeignKey("federations.id"))
    buyer: Mapped[str]
    product: Mapped[str]
    trade: Mapped[str] = mapped_column(default="tailoring", server_default="tailoring")  # who can make it
    spec: Mapped[dict] = mapped_column(JSON, default=dict)
    quantity: Mapped[int]
    price_per_piece: Mapped[int] = mapped_column(BigInteger)
    material_per_piece: Mapped[int] = mapped_column(BigInteger)
    overhead_total: Mapped[int] = mapped_column(BigInteger, default=0)
    due: Mapped[date] = mapped_column(Date)
    status: Mapped[OrderStatus] = mapped_column(String, default=OrderStatus.DRAFT)
    reserve: Mapped[int] = mapped_column(default=0)
    started_on: Mapped[date | None] = mapped_column(Date)
    sample_photo: Mapped[str | None]  # buyer-approved sample, the quality reference
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), index=True)  # the buyer's order this is a later round of
    # Cancelled: set at once; the status follows when finished pieces have been received and closed.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None]  # buyer | federation: whose wish it was
    cancel_reason: Mapped[str | None]  # as the buyer reads it
    cancel_kept: Mapped[int | None] = mapped_column(BigInteger)  # paise already spent that the terms let the federation keep
    extra_rounds: Mapped[int] = mapped_column(default=0, server_default=text("0"))  # samples the buyer agreed to beyond the terms
    extra_ask: Mapped[str | None]  # the federation asks for one more; waiting for the buyer
    # The federation buys the material, and work is checked at each step (materials.py, inspection.py).
    # False for orders that began before these steps existed: they finish the way they started.
    checked: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    shares: Mapped[list["GroupShare"]] = relationship(back_populates="order", order_by="GroupShare.group_id")


class GroupShare(Base):
    __tablename__ = "group_shares"
    __table_args__ = (UniqueConstraint("order_id", "group_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    capacity: Mapped[int]
    proposed: Mapped[int]
    approved_by: Mapped[str | None]
    order: Mapped[Order] = relationship(back_populates="shares")


class AssignmentStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("order_id", "member_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    capacity: Mapped[int]
    proposed: Mapped[int]
    accepted: Mapped[int | None]
    status: Mapped[AssignmentStatus] = mapped_column(String, default=AssignmentStatus.PROPOSED)


class CheckIn(Base):
    """Pieces finished on one day. A same-day re-report replaces the count; the event log keeps both."""

    __tablename__ = "checkins"
    __table_args__ = (UniqueConstraint("order_id", "member_id", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    day: Mapped[date] = mapped_column(Date)
    made: Mapped[int]
    channel: Mapped[str] = mapped_column(default="ivr")


class Absence(Base):
    """A reported absence. It excuses missed pieces, so it does not lower reliability."""

    __tablename__ = "absences"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    start: Mapped[date] = mapped_column(Date)  # first day away
    days: Mapped[int]
    reason: Mapped[str]


class JobStatus(StrEnum):
    PENDING = "pending"  # waiting for due_at
    PLACING = "placing"  # claimed by one scheduler process
    PLACED = "placed"  # the call exists; outcome not known yet
    ANSWERED = "answered"  # the call finished cleanly
    MISSED = "missed"  # unanswered or cut short; a retry job follows, or the leader is told
    SKIPPED = "skipped"  # not needed any more, or could not be placed (see note)


class CallJob(Base):
    """A call the scheduler will place: the evening round, or a retry after a missed call. Only calls
    placed from a job are ever retried, so a manual test call is never redialled."""

    __tablename__ = "call_jobs"
    __table_args__ = (UniqueConstraint("member_id", "order_id", "flow", "day", "attempt"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    flow: Mapped[str]  # checkin | statement | leader | offer
    ref_id: Mapped[int | None]  # payout line for a statement or transfer for an offer
    day: Mapped[date] = mapped_column(Date)  # the working day the call is about
    attempt: Mapped[int] = mapped_column(default=1)
    reason: Mapped[str]  # round | retry (later: callback, when someone else answered)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[JobStatus] = mapped_column(String, default=JobStatus.PENDING)
    call_id: Mapped[int | None] = mapped_column(ForeignKey("calls.id"), unique=True)
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None]


class TransferStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    LAPSED = "lapsed"  # replaced by a newer proposal, or nothing left to move


class Transfer(Base):
    """Extra work offered from another member or the reserve. Only acceptance changes commitments."""

    __tablename__ = "transfers"
    __table_args__ = (CheckConstraint(
        "(from_member IS NOT NULL AND reserve_pieces IS NULL) OR "
        "(from_member IS NULL AND reserve_pieces IS NOT NULL AND reserve_pieces BETWEEN 1 AND pieces)",
        name="transfer_source"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    from_member: Mapped[str | None] = mapped_column(ForeignKey("members.id"))  # None for reserve work
    reserve_pieces: Mapped[int | None]  # delivery target. pieces includes extras for expected rejects
    to_member: Mapped[str] = mapped_column(ForeignKey("members.id"))
    pieces: Mapped[int]
    status: Mapped[TransferStatus] = mapped_column(String, default=TransferStatus.PROPOSED)
    proposed_on: Mapped[date] = mapped_column(Date)


class Call(Base):
    """One phone call (or simulated call). state holds the ivr.dialog dict between inputs."""

    __tablename__ = "calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    flow: Mapped[str]
    ref_id: Mapped[int | None]  # assignment or transfer the call is about
    day: Mapped[date] = mapped_column(Date)
    state: Mapped[dict] = mapped_column(JSON)
    done: Mapped[bool] = mapped_column(default=False)
    dialled: Mapped[str | None]  # phone number actually rung (may be a test phone)
    provider_sid: Mapped[str | None] = mapped_column(index=True)  # Exotel Call Sid
    provider_status: Mapped[str | None]


class QualityDecision(StrEnum):
    PENDING = "pending"
    PASS = "pass"
    REWORK = "rework"


class QualityCheck(Base):
    """One look at a member's pieces against the approved sample: her first piece, a few midway, or a photo.
    The model only flags; the leader decides. The latest decision stands: rework stays open until a later pass."""

    __tablename__ = "quality_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    kind: Mapped[str] = mapped_column(default="photo", server_default="photo")  # inspection.KINDS
    pieces: Mapped[int] = mapped_column(default=1, server_default=text("1"))  # looked at
    faulty: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    photo: Mapped[str | None]  # None: checked in the hand
    checker: Mapped[str]
    flags: Mapped[list] = mapped_column(JSON, default=list)
    decision: Mapped[QualityDecision] = mapped_column(String, default=QualityDecision.PENDING)
    decided_by: Mapped[str | None]
    note: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Handover(Base):
    """Pieces a member gave her leader at the end, and how many passed the leader's check."""

    __tablename__ = "handovers"
    __table_args__ = (UniqueConstraint("order_id", "member_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    handed_in: Mapped[int]
    passed: Mapped[int]
    # Of the failed ones, spoiled by faulty material and not by her work: not held against her group, nor charged to it.
    material_faults: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    recorded_by: Mapped[str]
    paid: Mapped[int | None]  # pieces she is paid for; set when the buyer's receipt is recorded


class Delivery(Base):
    """One group's shipment and the buyer's receipt. Closing it locks the numbers and updates rates."""

    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("order_id", "group_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    day: Mapped[date] = mapped_column(Date)
    sent: Mapped[int]
    accepted: Mapped[int]  # by the buyer
    tagged: Mapped[dict] = mapped_column(JSON, default=dict)  # member -> rejects traced to her by tag
    buyer_ref: Mapped[str | None]  # goods receipt note number
    recorded_by: Mapped[str]
    closed_by: Mapped[str | None]


class PayoutStatus(StrEnum):
    DRAFT = "draft"  # statements ready; can be re-prepared until voting starts
    VOTING = "voting"
    APPROVED = "approved"
    PAID = "paid"


class Payout(Base):
    """One group's money for one order: what came in, what was deducted, the labour pool."""

    __tablename__ = "payouts"
    __table_args__ = (UniqueConstraint("order_id", "group_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    received: Mapped[int] = mapped_column(BigInteger)  # buyer accepted x price
    material: Mapped[int] = mapped_column(BigInteger)
    overhead: Mapped[int] = mapped_column(BigInteger)
    fund_bp: Mapped[int]
    group_fund: Mapped[int] = mapped_column(BigInteger)
    labour_pool: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[PayoutStatus] = mapped_column(String, default=PayoutStatus.DRAFT)
    prepared_by: Mapped[str]
    lines: Mapped[list["PayoutLine"]] = relationship(back_populates="payout", order_by="PayoutLine.member_id",
                                                      cascade="all, delete-orphan")
    disbursements: Mapped[list["Disbursement"]] = relationship(back_populates="payout", order_by="Disbursement.id")


class PayoutLine(Base):
    """One member's statement: what she made, what was paid for, her share."""

    __tablename__ = "payout_lines"
    __table_args__ = (UniqueConstraint("payout_id", "member_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    payout_id: Mapped[int] = mapped_column(ForeignKey("payouts.id"))
    member_id: Mapped[str] = mapped_column(ForeignKey("members.id"))
    payout: Mapped[Payout] = relationship(back_populates="lines")
    made: Mapped[int]  # handed in
    accepted: Mapped[int]  # paid pieces
    share: Mapped[int] = mapped_column(BigInteger)
    heard: Mapped[bool] = mapped_column(default=False)  # she heard this statement after her PIN
    vote: Mapped[str | None]  # core.payout.Vote
    voted_via: Mapped[str | None]
    disbursements: Mapped[list["Disbursement"]] = relationship(back_populates="line", order_by="Disbursement.attempt")


class BuyerPayment(Base):
    """Money the buyer paid the federation for an order. A payout is released only against it. A negative
    amount is a refund the federation paid back (family.refund)."""

    __tablename__ = "buyer_payments"
    __table_args__ = (UniqueConstraint("order_id", "ref"),)  # the same bank reference twice is one payment
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    amount: Mapped[int] = mapped_column(BigInteger)
    ref: Mapped[str]  # UTR or cheque number
    day: Mapped[date] = mapped_column(Date)
    recorded_by: Mapped[str]


class BuyerDeduction(Base):
    """The buyer paid less than the accepted pieces are worth, for one group (a penalty, a dispute).
    It lowers that group's payout, which then goes back to its members for a new vote (O-20)."""

    __tablename__ = "buyer_deductions"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    amount: Mapped[int] = mapped_column(BigInteger)  # paise
    reason: Mapped[str]
    recorded_by: Mapped[str]


class AdvanceStatus(StrEnum):
    OFFERED = "offered"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class Advance(Base):
    """Money for material before the buyer pays (D4, provisional): the federation lends it to the
    group's account, and it is repaid out of the material line of the group's payout, never on top
    of it, so no member's share changes because of it."""

    __tablename__ = "advances"
    __table_args__ = (UniqueConstraint("order_id", "group_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    lender: Mapped[str]  # federation (a bank later)
    amount: Mapped[int] = mapped_column(BigInteger)  # paise, at most the group's accepted pieces x material
    status: Mapped[AdvanceStatus] = mapped_column(String, default=AdvanceStatus.OFFERED)
    offered_by: Mapped[str]
    answered_by: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(default=0)  # payments tried; the key is per attempt
    pay_status: Mapped[str | None]  # processing | processed | failed
    pay_ref: Mapped[str | None]
    pay_to: Mapped[str | None]  # masked destination only
    pay_reason: Mapped[str | None]


class DisbursementStatus(StrEnum):
    PROCESSING = "processing"  # sent; the provider has not settled it yet
    PROCESSED = "processed"  # money reached her account
    FAILED = "failed"  # final; a retry is a new attempt with a new key


class Disbursement(Base):
    """One attempt to pay one member her share, or (no line) the group fund to the group's account.
    At most one attempt per line, and one group-fund attempt per payout, is not failed, so a second
    release can never pay twice."""

    __tablename__ = "disbursements"
    __table_args__ = (
        UniqueConstraint("line_id", "attempt"),
        Index("one_live_disbursement_per_line", "line_id", unique=True, postgresql_where=text("status != 'failed'")),
        Index("one_live_fund_transfer_per_payout", "payout_id", unique=True,
              postgresql_where=text("line_id IS NULL AND status != 'failed'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    payout_id: Mapped[int] = mapped_column(ForeignKey("payouts.id"))
    payout: Mapped[Payout] = relationship(back_populates="disbursements")
    line_id: Mapped[int | None] = mapped_column(ForeignKey("payout_lines.id"))  # None: the group fund
    line: Mapped[PayoutLine | None] = relationship(back_populates="disbursements")
    attempt: Mapped[int]
    key: Mapped[str] = mapped_column(unique=True)  # idempotency key sent to the provider
    amount: Mapped[int] = mapped_column(BigInteger)
    method: Mapped[str]  # upi | bank | none
    to: Mapped[str]  # masked destination only
    provider: Mapped[str]
    provider_ref: Mapped[str | None]
    status: Mapped[DisbursementStatus] = mapped_column(String, default=DisbursementStatus.PROCESSING)
    reason: Mapped[str | None]
    released_by: Mapped[str]


class Event(Base):
    """Hash-chained, append-only. See core.ledger and the trigger in db.py."""

    __tablename__ = "events"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    ts: Mapped[str]
    kind: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)  # always carries "actor": who said yes
    prev_hash: Mapped[str]
    hash: Mapped[str] = mapped_column(unique=True)


class Role(StrEnum):
    """Who signs in to the dashboard. Members never do: they use phone calls and their PIN."""

    ADMIN = "admin"  # runs the platform: federations and their first accounts
    OFFICE_BEARER = "office_bearer"  # one federation: orders, quality, money, its users
    LEADER = "leader"  # one SHG, through her own member record
    VIEWER = "viewer"  # one federation, read only (an auditor, a bank)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(unique=True)  # the login name, +91 and ten digits
    name: Mapped[str]
    role: Mapped[Role] = mapped_column(String)
    federation_id: Mapped[str | None] = mapped_column(ForeignKey("federations.id"))
    member_id: Mapped[str | None] = mapped_column(ForeignKey("members.id"), unique=True)  # a leader's own record
    password_hash: Mapped[str]
    must_change_password: Mapped[bool] = mapped_column(default=False)
    active: Mapped[bool] = mapped_column(default=True)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BuyerLink(Base):
    """A private, read-only tracking link for one order, sent to its buyer. Only the SHA-256 of the
    token is stored; the token itself is shown once, to the office bearer who creates it."""

    __tablename__ = "buyer_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String, unique=True)
    created_by: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None]
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when the buyer last opened it


class Switch(Base):
    """Something the platform admin turns on and off while the app runs. No row means off."""

    __tablename__ = "switches"
    name: Mapped[str] = mapped_column(String, primary_key=True)
    on: Mapped[bool]


class RequestStatus(StrEnum):
    NEW = "new"  # sent by the buyer; nobody has answered
    OFFERED = "offered"  # the federation sent terms; the buyer decides
    AGREED = "agreed"  # the buyer agreed to one version of the terms; the deposit is awaited
    ORDERED = "ordered"  # the deposit came in and the order exists
    DECLINED = "declined"
    CANCELLED = "cancelled"  # by the buyer
    SPAM = "spam"


class BuyerRequest(Base):
    """What a buyer asks for on the public form. It is not an order: it gives nobody work and moves no
    money. The buyer has no account; they return with a private link whose token is stored as a hash."""

    __tablename__ = "buyer_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String, unique=True)
    federation_id: Mapped[str | None] = mapped_column(ForeignKey("federations.id"), index=True)  # None: with the admin
    preferred_group: Mapped[str | None] = mapped_column(ForeignKey("groups.id"))  # a wish; the federation decides
    status: Mapped[RequestStatus] = mapped_column(String, default=RequestStatus.NEW)
    # Contact details: never in the event log, removed some time after the request ends (requests.tidy).
    contact: Mapped[str | None]
    organisation: Mapped[str | None]
    phone: Mapped[str | None] = mapped_column(index=True)
    email: Mapped[str | None]
    place: Mapped[str | None]  # where the goods go
    kind: Mapped[str]  # requests.KINDS: what sort of buyer
    heard: Mapped[str | None]  # how they heard of us
    state: Mapped[str]
    district: Mapped[str]
    product: Mapped[str]
    trade: Mapped[str]
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    quantity: Mapped[int]
    target_price: Mapped[int | None] = mapped_column(BigInteger)  # paise a piece
    due: Mapped[date] = mapped_column(Date)
    sample: Mapped[str] = mapped_column(default="hand")  # hand | photo: how they want to approve the sample
    photos: Mapped[list] = mapped_column(JSON, default=list)  # stored paths, added by the buyer after the call
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    called_by: Mapped[str | None]
    call_note: Mapped[str | None]
    reason: Mapped[str | None]  # why it was declined, as the buyer reads it
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    offers: Mapped[list["Offer"]] = relationship(back_populates="request", order_by="Offer.version")


class Offer(Base):
    """One version of the order sheet: price, date, details and terms. Never edited; a change is a new version."""

    __tablename__ = "offers"
    __table_args__ = (UniqueConstraint("request_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("buyer_requests.id"))
    version: Mapped[int]
    sheet: Mapped[dict] = mapped_column(JSON)  # what the buyer reads (requests.Sheet)
    material_per_piece: Mapped[int] = mapped_column(BigInteger)  # the federation's own costs: never shown to the buyer
    overhead_total: Mapped[int] = mapped_column(BigInteger)
    daily_wage: Mapped[int] = mapped_column(BigInteger)
    created_by: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request: Mapped[BuyerRequest] = relationship(back_populates="offers")


class SampleRound(Base):
    """One real sample for the buyer: sent, then approved or sent back with changes."""

    __tablename__ = "sample_rounds"
    __table_args__ = (UniqueConstraint("order_id", "round"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    round: Mapped[int]
    photo: Mapped[str]
    by_hand: Mapped[bool]
    note: Mapped[str | None]
    sent_by: Mapped[str]
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    approved: Mapped[bool | None]
    answer: Mapped[str | None]  # what to change
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GroupBrief(Base):
    """One group's copy of the approved sample, and its leader's word that she understood the order."""

    __tablename__ = "group_briefs"
    __table_args__ = (UniqueConstraint("order_id", "group_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    understood_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    question: Mapped[str | None]
    answer: Mapped[str | None]


class LoginSession(Base):
    """A signed-in browser. The cookie holds a random token; only its SHA-256 is stored here."""

    __tablename__ = "login_sessions"
    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Material(Base):
    """One thing an order is made from. Amounts are whole units; the amount in a piece is in thousandths."""

    __tablename__ = "materials"
    __table_args__ = (UniqueConstraint("order_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    name: Mapped[str]
    unit: Mapped[str]  # materials.UNITS
    per_piece: Mapped[int]  # thousandths of a unit
    waste_bp: Mapped[int]
    added_by: Mapped[str]


class MaterialMove(Base):
    """Material bought, sent to a group, handed to a member, found faulty or sent back. Rows are added, never changed,
    except that a leader answers the one sent to her."""

    __tablename__ = "material_moves"
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), index=True)
    kind: Mapped[str]  # bought | sent | handed | faulty | returned
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"))
    member_id: Mapped[str | None] = mapped_column(ForeignKey("members.id"))
    amount: Mapped[int]  # handed: below zero when a member gives some back to her leader
    good: Mapped[int | None]  # bought: matched the sample. sent: what the leader counted as usable, once she has answered
    cost: Mapped[int | None] = mapped_column(BigInteger)  # paise, for a purchase
    note: Mapped[str | None]  # the supplier, or what was wrong
    actor: Mapped[str]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    material: Mapped[Material] = relationship()


class DispatchCheck(Base):
    """The federation looks at some of a group's pieces before they go to the buyer. Too many faults: the batch goes back."""

    __tablename__ = "dispatch_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    looked_at: Mapped[int]
    faulty: Mapped[dict] = mapped_column(JSON, default=dict)  # member -> faulty pieces, from the label on her bundle
    ok: Mapped[bool]
    lot: Mapped[int]  # pieces that may be sent after this check
    note: Mapped[str | None]
    checked_by: Mapped[str]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the leader has gone through the batch again


class BuyerReport(Base):
    """A fault the buyer reports from their private page. It changes no count and no money: the office bearer does."""

    __tablename__ = "buyer_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)  # the buyer's order, whichever round
    pieces: Mapped[int]
    reason: Mapped[str]
    label: Mapped[str | None]  # what the bundle's label says
    photo: Mapped[str | None]
    answer: Mapped[str | None]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
