"""Capacity from measured numbers, not self-reported ones.

group capacity = sum(rate x days free x reliability) x group pass rate,
capped by the group's bottleneck (usually the leader's checking time).
"""

from dataclasses import dataclass

from .money import BP

DECLARED_RATE_TRUST_BP = 6000  # count 60% of a self-declared rate until measured
RECENT_WEIGHT_BP = 4000  # weight of the newest order when updating a measured rate


@dataclass(frozen=True)
class MemberCapacity:
    member_id: str
    pieces_per_day: int
    days_free: int
    reliability_bp: int  # pieces delivered / pieces committed; explained absences excluded


@dataclass(frozen=True)
class GroupCapacity:
    group_id: str
    members: tuple[MemberCapacity, ...]
    pass_rate_bp: int
    bottleneck_pieces: int | None = None  # e.g. leader checks 250/day x 10 days


def member_pieces(m: MemberCapacity) -> int:
    return m.pieces_per_day * m.days_free * m.reliability_bp // BP


def group_pieces(g: GroupCapacity) -> int:
    raw = sum(member_pieces(m) for m in g.members) * g.pass_rate_bp // BP
    return raw if g.bottleneck_pieces is None else min(raw, g.bottleneck_pieces)


def starting_rate(declared_pieces_per_day: int) -> int:
    return declared_pieces_per_day * DECLARED_RATE_TRUST_BP // BP


def update_rate(current: int, observed: int) -> int:
    """Exponentially weighted: recent orders count for more. Rounded half up."""
    return (current * (BP - RECENT_WEIGHT_BP) + observed * RECENT_WEIGHT_BP + BP // 2) // BP


def ratio_bp(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        return BP
    return min(BP, numerator * BP // denominator)


def reliability_bp(delivered: int, committed: int, excused: int = 0) -> int:
    """Pieces lost to a reported absence (illness, harvest, family event) are not counted against her."""
    return ratio_bp(delivered, max(committed - excused, 0))


def owed_by(days: int, per_day_bp: int, other: list[tuple[int, int]]) -> int:
    """Pieces of other accepted work that must be made within the next `days` working days.

    per_day_bp is pieces a day x BP. other is (working days until that order is due, pieces still to
    make). Work due sooner is owed in full. Work due later is owed only for the part that will not fit
    after `days`, so a far-off order does not block a near one.
    """
    owed = sum(left for due, left in other if due <= days)
    later = sorted(((due, left) for due, left in other if due > days), reverse=True)
    carried = 0  # going backwards from the last due date
    for i, (due, left) in enumerate(later):
        starts = later[i + 1][0] if i + 1 < len(later) else days
        carried = max(carried + left - per_day_bp * (due - starts) // BP, 0)
    return owed + carried
