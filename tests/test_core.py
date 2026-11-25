import pytest

from paaludar.core import allocation, capacity, costing, guard, ledger, payout
from paaludar.core.money import format_inr, rupees, split_by_weight


def test_rupees_and_format():
    assert rupees("12.50") == 1250
    assert rupees(2496) == 249600
    with pytest.raises(TypeError):
        rupees(12.5)
    with pytest.raises(ValueError):
        rupees("0.001")
    assert format_inr(249600) == "2,496"
    assert format_inr(1_00_00_000_00) == "1,00,00,000"
    assert format_inr(1250) == "12.50"


def test_split_by_weight_sums_exactly():
    parts = split_by_weight(100, {"a": 1, "b": 1, "c": 1})
    assert sum(parts.values()) == 100
    assert parts == {"a": 34, "b": 33, "c": 33}


def test_quote_flags_below_cost():
    inputs = costing.CostInputs(
        quantity=10_000, material_per_piece=rupees(18), daily_wage=rupees(400),
        pieces_per_day=20, overhead_total=rupees(20_000), margin_bp=1000,
    )
    q = costing.quote(inputs, buyer_price_per_piece=rupees(35))
    assert q.cost_per_piece == rupees(18 + 20 + 2)
    assert q.floor_price_per_piece == rupees(44)
    assert q.below_cost and q.below_floor
    assert q.gap_total == rupees(9) * 10_000


def test_capacity_matches_brief_example():
    members = tuple(capacity.MemberCapacity(f"m{i}", 18, 10, 9000) for i in range(12))
    g = capacity.GroupCapacity("g1", members, pass_rate_bp=9500, bottleneck_pieces=2500)
    assert capacity.group_pieces(g) == 1846  # 12 x 162 = 1944, x 0.95; brief says "about 1,850"
    assert capacity.starting_rate(30) == 18
    assert capacity.reliability_bp(delivered=80, committed=100, excused=20) == 10000


def test_capped_split_respects_caps_and_reports_shortfall():
    shares, unplaced = allocation.capped_split(1000, {"a": 100, "b": 2000, "c": 2000})
    assert shares["a"] <= 100 and sum(shares.values()) == 1000 and unplaced == 0
    shares, unplaced = allocation.capped_split(5000, {"a": 100, "b": 200})
    assert shares == {"a": 100, "b": 200} and unplaced == 4700


def test_split_order_reserve_and_new_groups():
    groups = [
        allocation.GroupInput("g1", 3500), allocation.GroupInput("g2", 3200),
        allocation.GroupInput("g3", 3000), allocation.GroupInput("g4", 1500, is_new=True),
    ]
    s = allocation.split_order(10_000, groups)
    assert s.reserve == 1000
    assert sum(s.shares.values()) == 9000
    assert s.shares["g4"] >= 900  # new-group set-aside
    assert all(s.shares[g.group_id] <= g.capacity for g in groups)
    assert s.unplaced == 0


def test_rebalance_needs_spare_capacity():
    shares = {"a": 100, "b": 100, "c": 100}
    cap = {"a": 120, "b": 110, "c": 150}
    new, offers, unplaced = allocation.rebalance(shares, cap, "a", 40)
    assert new["a"] == 40 and sum(new.values()) == 300 - unplaced
    assert offers["b"] <= 10 and offers["c"] <= 50


def test_payout_matches_call_script():
    work = [payout.MemberWork("m1", 212, 208), payout.MemberWork("m2", 200, 192)]
    plan = payout.plan_payout(received=rupees(4800), material=0, group_fund_bp=0, work=work)
    assert plan.statements[0].share == rupees(2496)
    assert sum(s.share for s in plan.statements) == plan.labour_pool


def test_payout_deducts_costs_then_fund():
    work = [payout.MemberWork("a", 110, 100), payout.MemberWork("b", 100, 100)]
    plan = payout.plan_payout(received=rupees(9600), material=rupees(3780), overhead=rupees(200),
                              group_fund_bp=1000, work=work)
    assert plan.group_fund == rupees(562) and plan.labour_pool == rupees(5058)  # 10% of 5,620 after costs
    assert [s.share for s in plan.statements] == [rupees(2529), rupees(2529)]
    with pytest.raises(ValueError):
        payout.plan_payout(received=rupees(3000), material=rupees(3780), group_fund_bp=0, work=work)


def test_vote_rules():
    members = ["a", "b", "c", "d"]
    V = payout.Vote
    assert not payout.tally(members, {"a": V.APPROVE, "b": V.APPROVE}, {"a", "b"}).passed
    assert payout.tally(members, {"a": V.APPROVE, "b": V.APPROVE, "c": V.APPROVE}, set(members)).passed
    r = payout.tally(members, {m: V.APPROVE for m in "abc"} | {"d": V.DISPUTE}, set(members))
    assert not r.passed and r.disputes == ("d",)
    # an approval from someone who has not heard her statement does not count
    assert not payout.tally(members, {m: V.APPROVE for m in "abc"}, {"a", "b"}).passed


def test_ledger_detects_tampering():
    entries, prev = [], None
    for i in range(5):
        prev = ledger.make_entry(prev, f"2026-11-25T10:0{i}:00Z", "count", {"n": i})
        entries.append(prev)
    assert ledger.verify(entries) is None
    e = entries[2]
    entries[2] = ledger.Entry(e.seq, e.ts, e.kind, {"n": 99}, e.prev_hash, e.hash)
    assert ledger.verify(entries) == 2


def test_guard():
    ok, _ = guard.check("ನೀವು 212 ಚೀಲ ಮಾಡಿದ್ದೀರಿ. 208 ಸ್ವೀಕರಿಸಲಾಗಿದೆ. ನಿಮ್ಮ ಪಾಲು 2,496 ರೂಪಾಯಿ.", [212, 208, 2496])
    assert ok
    ok, why = guard.check("You made 212 bags. 208 accepted. Your share is 2,469 rupees.", [212, 208, 2496])
    assert not ok and "2469" in why
    assert guard.check("आपने २१२ थैले बनाए, 208 स्वीकार, 2496 रुपये", [212, 208, 2496])[0]
