"""Member payouts and the group vote that releases them."""

from dataclasses import dataclass
from enum import StrEnum

from .money import apply_bp, split_by_weight


@dataclass(frozen=True)
class MemberWork:
    member_id: str
    made: int
    accepted: int


@dataclass(frozen=True)
class Statement:
    member_id: str
    made: int
    accepted: int
    share: int  # paise


@dataclass(frozen=True)
class PayoutPlan:
    received: int  # paise paid by the buyer for this group's accepted pieces
    material: int
    overhead: int  # transport, packing, checking
    group_fund: int
    labour_pool: int
    statements: tuple[Statement, ...]


def plan_payout(
    received: int, material: int, group_fund_bp: int, work: list[MemberWork], overhead: int = 0
) -> PayoutPlan:
    """Labour pool = received - material - overhead - group fund; split by accepted pieces.

    The fund is a share of what is left after costs. Shares sum to the pool exactly.
    """
    if any(w.accepted > w.made or w.accepted < 0 for w in work):
        raise ValueError("accepted must be between 0 and made")
    if not 0 <= group_fund_bp <= 10_000:
        raise ValueError("group fund must be 0 to 100%")
    after_costs = received - material - overhead
    if after_costs < 0:
        raise ValueError("buyer payment does not cover material and overhead")
    fund = apply_bp(after_costs, group_fund_bp)
    pool = after_costs - fund
    shares = split_by_weight(pool, {w.member_id: w.accepted for w in work})
    return PayoutPlan(
        received=received,
        material=material,
        overhead=overhead,
        group_fund=fund,
        labour_pool=pool,
        statements=tuple(Statement(w.member_id, w.made, w.accepted, shares[w.member_id]) for w in work),
    )


class Vote(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    DISPUTE = "dispute"  # she disagrees with her own numbers


@dataclass(frozen=True)
class VoteResult:
    passed: bool
    approvals: int
    eligible: int
    disputes: tuple[str, ...]
    reason: str


def tally(eligible: list[str], votes: dict[str, Vote], heard: set[str]) -> VoteResult:
    """Payout passes when more than half of ALL members approve, every approver has heard
    her own statement, and no dispute is open."""
    eligible_set = set(eligible)
    counted = {m: v for m, v in votes.items() if m in eligible_set and m in heard}
    approvals = sum(1 for v in counted.values() if v is Vote.APPROVE)
    disputes = tuple(sorted(m for m, v in counted.items() if v is Vote.DISPUTE))
    if disputes:
        return VoteResult(False, approvals, len(eligible_set), disputes, "open disputes")
    if approvals * 2 <= len(eligible_set):
        return VoteResult(False, approvals, len(eligible_set), (), "not enough approvals")
    return VoteResult(True, approvals, len(eligible_set), (), "passed")
