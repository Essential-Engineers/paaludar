"""What each member delivered, what the buyer paid for, and what that teaches us about her.

A member hands her pieces to the leader, who checks them (handed_in >= passed). The group sends
passed pieces to the buyer, who accepts some. Rejects the buyer returns with a member's tag count
against her; untagged losses (and passed pieces the buyer did not need) are spread by passed pieces.
"""

from dataclasses import dataclass

from .capacity import ratio_bp, reliability_bp, update_rate
from .money import split_by_weight


@dataclass(frozen=True)
class Handover:
    member_id: str
    handed_in: int
    passed: int  # after the leader's check


def paid_pieces(handovers: list[Handover], sent: int, accepted: int, tagged: dict[str, int]) -> dict[str, int]:
    """Pieces each member is paid for. Sums to `accepted` exactly."""
    passed = {h.member_id: h.passed for h in handovers}
    if any(not 0 <= h.passed <= h.handed_in for h in handovers):
        raise ValueError("passed must be between 0 and handed in")
    if not 0 <= accepted <= sent <= sum(passed.values()):
        raise ValueError("need accepted <= sent <= pieces passed by the leader")
    if any(m not in passed or not 0 <= n <= passed[m] for m, n in tagged.items()):
        raise ValueError("tagged rejects must be members of this group, at most her passed pieces")
    if sum(tagged.values()) > sent - accepted:
        raise ValueError("more tagged rejects than the buyer rejected")
    left = {m: p - tagged.get(m, 0) for m, p in passed.items()}
    untagged = sum(left.values()) - accepted  # untagged rejects + passed pieces not sent
    loss = split_by_weight(untagged, left)  # loss[m] <= left[m] because untagged <= sum(left)
    return {m: left[m] - loss[m] for m in passed}


def group_pass_bp(handed_in: int, passed: int, sent: int, accepted: int, material_faults: int = 0) -> int | None:
    """Share of pieces made that were good: leader check and buyer rejects count, pieces the
    buyer did not need do not, nor do pieces spoiled by faulty material. None when nothing else was handed in."""
    if handed_in <= material_faults:
        return None
    return ratio_bp(passed - (sent - accepted), handed_in - material_faults)


@dataclass(frozen=True)
class MemberRecord:
    member_id: str
    committed: int  # accepted share at the end, after moves
    handed_in: int
    work_days: int  # from the first production day to her last working day, minus absence
    absent_days: int  # reported absence inside the production window
    rate: int  # pieces/day used for this order
    measured: bool  # False while rate is still the discounted declared rate
    reliability_bp: int


@dataclass(frozen=True)
class MemberUpdate:
    member_id: str
    observed_rate: int | None
    rate: int
    excused: int
    order_reliability_bp: int
    reliability_bp: int


def update_member(r: MemberRecord) -> MemberUpdate:
    """Rate: the first real order replaces the declared rate, later ones are blended in.
    Reliability: pieces lost to a reported absence are excused."""
    observed = None
    new_rate = r.rate
    if r.handed_in > 0 and r.work_days > 0:
        observed = (r.handed_in + r.work_days // 2) // r.work_days
        new_rate = update_rate(r.rate, observed) if r.measured else observed
    excused = min(r.absent_days * r.rate, max(r.committed - r.handed_in, 0))
    this_order = reliability_bp(r.handed_in, r.committed, excused)
    return MemberUpdate(r.member_id, observed, new_rate, excused, this_order,
                        update_rate(r.reliability_bp, this_order))
