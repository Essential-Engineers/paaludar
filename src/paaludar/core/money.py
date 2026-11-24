"""Money is integer paise everywhere. Ratios are integer basis points (10000 = 100%)."""

from decimal import ROUND_HALF_UP, Decimal

BP = 10_000


def rupees(value: str | int | Decimal) -> int:
    """Rupees to paise. Accepts '12', '12.50', 12. Rejects floats and sub-paise amounts."""
    if isinstance(value, float):
        raise TypeError("pass rupees as str, int or Decimal, not float")
    d = Decimal(str(value).replace(",", ""))
    paise = d * 100
    if paise != paise.to_integral_value():
        raise ValueError(f"{value} rupees has a fraction of a paisa")
    return int(paise)


def apply_bp(amount: int, bp: int) -> int:
    """amount * bp / 10000, rounded half up. Used for margins and fees."""
    return int((Decimal(amount) * bp / BP).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def split_by_weight(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Split an integer total in proportion to weights. Parts always sum to total.

    Largest remainder method; ties broken by key so the result is reproducible.
    """
    if total < 0:
        raise ValueError("total must be non-negative")
    weight_sum = sum(weights.values())
    if any(w < 0 for w in weights.values()):
        raise ValueError("weights must be non-negative")
    if weight_sum == 0:
        if total:
            raise ValueError("cannot split a non-zero total with zero weights")
        return {k: 0 for k in weights}
    floors = {k: total * w // weight_sum for k, w in weights.items()}
    left = total - sum(floors.values())
    by_remainder = sorted(weights, key=lambda k: (-(total * weights[k] % weight_sum), k))
    for k in by_remainder[:left]:
        floors[k] += 1
    return floors


def format_inr(paise: int) -> str:
    """2_49_600 paise -> '2,496'. Indian digit grouping; paise shown only when non-zero."""
    sign = "-" if paise < 0 else ""
    r, p = divmod(abs(paise), 100)
    s = str(r)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return f"{sign}{s}.{p:02d}" if p else f"{sign}{s}"
