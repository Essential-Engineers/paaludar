"""Split an order across groups, and a group's share across members.

These functions only propose. Nothing is assigned until a human approves
(federation for group shares, each member for her own number).
"""

from dataclasses import dataclass, field

from .money import BP, split_by_weight


def capped_split(total: int, capacity: dict[str, int]) -> tuple[dict[str, int], int]:
    """Split total in proportion to capacity, never above anyone's capacity.

    Returns (shares, unplaced). unplaced > 0 means total capacity is too small.
    Water-filling: whoever hits their cap is frozen and the rest is re-split.
    """
    shares = {k: 0 for k in capacity}
    open_ = {k: c for k, c in capacity.items() if c > 0}
    left = total
    while left > 0 and open_:
        proposal = split_by_weight(left, open_)
        capped = {k for k, v in proposal.items() if shares[k] + v >= capacity[k]}
        if not capped:
            for k, v in proposal.items():
                shares[k] += v
            return shares, 0
        for k in capped:
            left -= capacity[k] - shares[k]
            shares[k] = capacity[k]
            del open_[k]
    return shares, max(left, 0)


def split_among_few(total: int, capacity: dict[str, int], each: int = 10) -> dict[str, int]:
    """capped_split, asking as few people as fit: about one for every `each` pieces, most room first.
    A handful of pieces spread over a whole group is many calls, and rounding up for rejects wastes work."""
    ask = sorted((k for k, c in capacity.items() if c > 0), key=lambda k: (-capacity[k], k))
    n = -(-total // each)
    while n < len(ask) and sum(capacity[k] for k in ask[:n]) < total:
        n += 1
    return capped_split(total, {k: capacity[k] for k in ask[:n]})[0]


@dataclass(frozen=True)
class GroupInput:
    group_id: str
    capacity: int  # from capacity.group_pieces
    is_new: bool = False  # fewer than N delivered orders


@dataclass
class OrderSplit:
    shares: dict[str, int]
    reserve: int  # held back for re-allocation during the order
    unplaced: int  # demand above total capacity; federation must renegotiate or decline
    notes: list[str] = field(default_factory=list)


def split_order(
    quantity: int,
    groups: list[GroupInput],
    reserve_bp: int = 1000,
    new_group_bp: int = 1000,
) -> OrderSplit:
    """Propose each group's share of an order.

    - reserve_bp of the order is held back and handed out later to groups running ahead.
    - new_group_bp of the allocatable amount is offered to new groups first, so established
      groups don't take everything.
    """
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    reserve = quantity * reserve_bp // BP
    allocatable = quantity - reserve
    capacity = {g.group_id: g.capacity for g in groups}
    shares = {g.group_id: 0 for g in groups}
    notes: list[str] = []

    new_cap = {g.group_id: g.capacity for g in groups if g.is_new}
    target = min(allocatable * new_group_bp // BP, sum(new_cap.values()))
    plain, plain_unplaced = capped_split(allocatable, capacity)
    if sum(plain[k] for k in new_cap) >= target:
        # The set-aside is a floor: when a plain split already gives new groups enough, use it.
        return OrderSplit(shares=plain, reserve=reserve, unplaced=plain_unplaced,
                          notes=[f"capacity is {plain_unplaced + reserve} pieces short of the order"] if plain_unplaced else [])
    if target:
        new_shares, _ = capped_split(target, new_cap)
        for k, v in new_shares.items():
            shares[k] += v
        notes.append(f"{target} pieces set aside for new groups")

    remaining_cap = {k: capacity[k] - shares[k] for k in capacity}
    rest, unplaced = capped_split(allocatable - sum(shares.values()), remaining_cap)
    for k, v in rest.items():
        shares[k] += v

    if unplaced:
        notes.append(f"capacity is {unplaced + reserve} pieces short of the order")
    return OrderSplit(shares=shares, reserve=reserve, unplaced=unplaced, notes=notes)


def rebalance(
    shares: dict[str, int], capacity: dict[str, int], member_id: str, new_amount: int
) -> tuple[dict[str, int], dict[str, int], int]:
    """A member asks for fewer pieces (or falls behind). Propose who takes the difference.

    Returns (new_shares, offers, unplaced). offers lists extra pieces each receiver must accept;
    the move happens only once they do.
    """
    if not 0 <= new_amount <= shares[member_id]:
        raise ValueError("new amount must be between 0 and the current share")
    freed = shares[member_id] - new_amount
    spare = {k: max(capacity[k] - shares[k], 0) for k in shares if k != member_id}
    offers, unplaced = capped_split(freed, spare)
    offers = {k: v for k, v in offers.items() if v}
    new_shares = dict(shares)
    new_shares[member_id] = new_amount
    for k, v in offers.items():
        new_shares[k] += v
    return new_shares, offers, unplaced
