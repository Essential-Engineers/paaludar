"""Tables. All money columns are integer paise; all ratios are integer basis points."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import JSON, BigInteger, Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Federation(Base):
    __tablename__ = "federations"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # LokOS ID
    name: Mapped[str]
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
    federation: Mapped[Federation] = relationship(back_populates="groups")
    members: Mapped[list["Member"]] = relationship(back_populates="group", order_by="Member.id")


class Member(Base):
    __tablename__ = "members"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # LokOS member ID
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    name: Mapped[str]
    phone: Mapped[str]
    language: Mapped[str] = mapped_column(default="kn")  # kn | hi
    upi_id: Mapped[str | None]
    pin_hash: Mapped[str | None]
    declared_rate: Mapped[int]  # pieces/day she said at onboarding
    measured_rate: Mapped[int | None]  # pieces/day from trial batch and real orders
    reliability_bp: Mapped[int] = mapped_column(default=9000)
    group: Mapped[Group] = relationship(back_populates="members")


class OrderStatus(StrEnum):
    DRAFT = "draft"  # fields extracted, leader still confirming
    COSTED = "costed"
    SPLIT_PROPOSED = "split_proposed"
    SPLIT_APPROVED = "split_approved"
    IN_PRODUCTION = "in_production"
    DELIVERED = "delivered"
    PAID = "paid"


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    federation_id: Mapped[str] = mapped_column(ForeignKey("federations.id"))
    buyer: Mapped[str]
    product: Mapped[str]
    spec: Mapped[dict] = mapped_column(JSON, default=dict)
    quantity: Mapped[int]
    price_per_piece: Mapped[int] = mapped_column(BigInteger)
    material_per_piece: Mapped[int] = mapped_column(BigInteger)
    overhead_total: Mapped[int] = mapped_column(BigInteger, default=0)
    due: Mapped[date] = mapped_column(Date)
    status: Mapped[OrderStatus] = mapped_column(String, default=OrderStatus.DRAFT)
    reserve: Mapped[int] = mapped_column(default=0)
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


class Event(Base):
    """Hash-chained, append-only. See core.ledger and the trigger in db.py."""

    __tablename__ = "events"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    ts: Mapped[str]
    kind: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)  # always carries "actor": who said yes
    prev_hash: Mapped[str]
    hash: Mapped[str] = mapped_column(unique=True)
