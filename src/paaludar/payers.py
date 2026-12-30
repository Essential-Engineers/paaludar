"""Who actually moves the money. On a real site that is the federation (ManualPayer): it pays from its own
bank or UPI app and records each payment with its reference. SimulatedPayer is for the demo and development.

A real provider (RazorpayX, Cashfree Payouts) slots in as another Payer. They answer "processing"
first and settle later, so a transfer is only final when status() says so. The idempotency key is
sent with every request, so asking twice with the same key never pays twice.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Literal, Protocol

from .db import settings

Status = Literal["processing", "processed", "failed"]

VPA = re.compile(r"^[a-z0-9.\-_]{2,256}@[a-z]{2,64}$", re.I)
IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCOUNT = re.compile(r"^\d{9,18}$")


@dataclass(frozen=True)
class Destination:
    method: Literal["upi", "bank"]
    upi_id: str | None = None
    account: str | None = None
    ifsc: str | None = None

    @property
    def masked(self) -> str:
        """Safe for logs, events and screens: never the full UPI ID or account number."""
        if self.method == "upi":
            name, _, handle = (self.upi_id or "").partition("@")
            return f"{name[:2]}***@{handle}"
        return f"XXXX{(self.account or '')[-4:]} {self.ifsc}"


def problem(d: Destination) -> str | None:
    """Format checks a member's account must pass before it is saved."""
    if d.method == "upi":
        return None if d.upi_id and VPA.match(d.upi_id) else "invalid UPI ID"
    if not d.account or not ACCOUNT.match(d.account):
        return "invalid account number"
    if not d.ifsc or not IFSC.match(d.ifsc):
        return "invalid IFSC code"
    return None


@dataclass(frozen=True)
class Result:
    status: Status
    provider_ref: str | None = None
    reason: str | None = None


class Payer(Protocol):
    name: str

    def send(self, key: str, amount: int, to: Destination) -> Result: ...

    def status(self, provider_ref: str) -> Result: ...


class SimulatedPayer:
    """Settles at once. The outcome depends only on the destination, so a demo is repeatable:
    a UPI ID starting with "failure" or a bank account ending in 0000 fails, like a provider's
    test data. Same key, same answer."""

    name = "simulated"

    def send(self, key: str, amount: int, to: Destination) -> Result:
        ref = "sim_" + hashlib.sha256(key.encode()).hexdigest()[:16]
        if amount <= 0:
            return Result("failed", ref, "amount must be positive")
        if reason := problem(to):
            return Result("failed", ref, reason)
        if to.method == "upi" and to.upi_id.lower().startswith("failure"):
            return Result("failed", ref, "UPI ID not found at the bank")
        if to.method == "bank" and to.account.endswith("0000"):
            return Result("failed", ref, "account closed")
        return Result("processed", ref)

    def status(self, provider_ref: str) -> Result:
        return Result("processed", provider_ref)  # send() already settled; nothing stays processing


class ManualPayer:
    """The app moves nothing. A payment waits as "processing" until an office bearer records that she
    made it, or that it could not be made (disbursements.record_paid, record_unpaid)."""

    name = "manual"

    def send(self, key: str, amount: int, to: Destination | None) -> Result:
        if amount <= 0:
            return Result("failed", None, "amount must be positive")
        if to and (reason := problem(to)):
            return Result("failed", None, reason)
        return Result("processing")

    def status(self, provider_ref: str) -> Result:
        return Result("processing", provider_ref)  # only a person can say


def payer() -> Payer:
    return ManualPayer() if settings.pays_by_hand else SimulatedPayer()
