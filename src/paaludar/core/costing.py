"""Costing: stop a group quoting below its own cost."""

from dataclasses import dataclass

from .money import BP, apply_bp, ceil_div


@dataclass(frozen=True)
class CostInputs:
    quantity: int
    material_per_piece: int  # paise
    daily_wage: int  # paise; what a member should earn for a full day
    pieces_per_day: int  # measured rate for this product
    overhead_total: int  # paise; transport, packing, checking for the whole order
    margin_bp: int = 1000  # group's margin on top of cost


@dataclass(frozen=True)
class Quote:
    labour_per_piece: int
    overhead_per_piece: int
    cost_per_piece: int
    floor_price_per_piece: int  # cost plus margin
    buyer_price_per_piece: int
    gap_per_piece: int  # floor minus buyer price; positive means the buyer pays too little
    gap_total: int
    below_cost: bool  # buyer price does not cover cost; the group loses money
    below_floor: bool  # covers cost but not the margin


def quote(inputs: CostInputs, buyer_price_per_piece: int) -> Quote:
    if inputs.quantity <= 0 or inputs.pieces_per_day <= 0:
        raise ValueError("quantity and pieces_per_day must be positive")
    if not 0 <= inputs.margin_bp <= BP:
        raise ValueError("margin_bp out of range")
    # Round costs up so the group is never under-costed by rounding.
    labour = ceil_div(inputs.daily_wage, inputs.pieces_per_day)
    overhead = ceil_div(inputs.overhead_total, inputs.quantity)
    cost = inputs.material_per_piece + labour + overhead
    floor = cost + apply_bp(cost, inputs.margin_bp)
    gap = floor - buyer_price_per_piece
    return Quote(
        labour_per_piece=labour,
        overhead_per_piece=overhead,
        cost_per_piece=cost,
        floor_price_per_piece=floor,
        buyer_price_per_piece=buyer_price_per_piece,
        gap_per_piece=gap,
        gap_total=gap * inputs.quantity,
        below_cost=buyer_price_per_piece < cost,
        below_floor=buyer_price_per_piece < floor,
    )
