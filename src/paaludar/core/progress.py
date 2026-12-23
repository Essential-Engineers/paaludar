"""Daily progress and proposed moves when someone falls behind.

Projection, not blame: a member is short when her remaining pieces exceed what
her observed rate can make in the days she has left. Moves are only proposed;
each receiver must accept.
"""

from dataclasses import dataclass, field

from .capacity import update_rate
from .money import BP

MIN_DAYS_OBSERVED = 2  # before this, trust the prior rate
SPARE_TRUST_BP = 9000  # offer receivers at most 90% of their projected spare
MIN_MOVE_BP = 500  # ignore shortfalls under 5% of her commitment
MIN_MOVE_PIECES = 5


@dataclass(frozen=True)
class MemberProgress:
    member_id: str
    committed: int
    made: int
    days_reported: int
    prior_rate: int
    days_out: int = 0  # reported absence within the remaining days
    elsewhere: int = 0  # pieces she owes other orders in the same days; she is offered no work on top of them


@dataclass(frozen=True)
class Move:
    from_member: str
    to_member: str
    pieces: int


@dataclass
class MovePlan:
    moves: list[Move] = field(default_factory=list)
    short: dict[str, int] = field(default_factory=dict)  # member -> projected shortfall
    unplaced: int = 0  # shortfall nobody in the group has room for


def rate(p: MemberProgress) -> int:
    if p.days_reported < MIN_DAYS_OBSERVED:
        return p.prior_rate
    return update_rate(p.prior_rate, p.made // p.days_reported)


def can_make(p: MemberProgress, days_left: int) -> int:
    return rate(p) * max(days_left - p.days_out, 0)


def remaining(p: MemberProgress) -> int:
    return max(p.committed - p.made, 0)


def expected_by(committed: int, days_elapsed: int, days_total: int) -> int:
    if days_total <= 0:
        return committed
    return committed * min(days_elapsed, days_total) // days_total


def plan_moves(members: list[MemberProgress], days_left: int) -> MovePlan:
    plan = MovePlan()
    spare: dict[str, int] = {}
    for p in sorted(members, key=lambda p: p.member_id):
        gap = remaining(p) - can_make(p, days_left)
        threshold = max(p.committed * MIN_MOVE_BP // BP, MIN_MOVE_PIECES)
        if gap >= threshold:
            plan.short[p.member_id] = gap
        elif gap + p.elsewhere < 0 and p.days_out == 0:
            spare[p.member_id] = -(gap + p.elsewhere) * SPARE_TRUST_BP // BP
    # Fill whoever has the most room first: each move is a phone call, so fewer is better.
    for giver, gap in plan.short.items():
        for taker in sorted(spare, key=lambda k: (-spare[k], k)):
            if gap == 0:
                break
            n = min(gap, spare[taker])
            if n > 0:
                plan.moves.append(Move(giver, taker, n))
                spare[taker] -= n
                gap -= n
        plan.unplaced += gap
    return plan
