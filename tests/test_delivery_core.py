import pytest

from paaludar.core import delivery as d
from paaludar.core.capacity import update_rate

H = [d.Handover("a", 110, 100), d.Handover("b", 50, 50), d.Handover("c", 60, 50)]


def test_paid_pieces_tagged_rejects_hit_her_and_the_rest_are_shared():
    paid = d.paid_pieces(H, sent=200, accepted=190, tagged={"b": 4})
    # left after tags 100/46/50; 6 untagged split by largest remainder -> 3/1/2
    assert paid == {"a": 97, "b": 45, "c": 48} and sum(paid.values()) == 190


def test_surplus_the_buyer_did_not_need_is_shared_not_blamed():
    paid = d.paid_pieces([d.Handover("a", 60, 60), d.Handover("b", 60, 60)], sent=100, accepted=100, tagged={})
    assert paid == {"a": 50, "b": 50}
    assert d.group_pass_bp(120, 120, 100, 100) == 10_000  # surplus does not lower the pass rate


@pytest.mark.parametrize("sent, accepted, tagged", [
    (200, 201, {}),          # accepted more than sent
    (201, 190, {}),          # sent more than passed
    (200, 190, {"b": 11}),   # more tagged than rejected
    (200, 190, {"z": 1}),    # not in the group
])
def test_paid_pieces_rejects_impossible_receipts(sent, accepted, tagged):
    with pytest.raises(ValueError):
        d.paid_pieces(H, sent, accepted, tagged)


def test_group_pass_counts_leader_and_buyer_rejects():
    assert d.group_pass_bp(220, 200, 200, 190) == 190 * 10_000 // 220
    assert d.group_pass_bp(0, 0, 0, 0) is None


def _rec(**kw):
    base = dict(member_id="a", committed=300, handed_in=300, work_days=15, absent_days=0,
                rate=12, measured=False, reliability_bp=9000)
    return d.MemberRecord(**{**base, **kw})


def test_first_order_replaces_declared_rate_then_blends():
    assert d.update_member(_rec()).rate == 20
    u = d.update_member(_rec(rate=20, measured=True, handed_in=450))
    assert u.observed_rate == 30 and u.rate == update_rate(20, 30) == 24


def test_reported_absence_is_excused():
    u = d.update_member(_rec(rate=20, measured=True, handed_in=240, absent_days=3))
    assert u.excused == 60 and u.order_reliability_bp == 10_000 and u.reliability_bp == 9400
    unexcused = d.update_member(_rec(rate=20, measured=True, handed_in=240))
    assert unexcused.order_reliability_bp == 8000


def test_nothing_handed_in_keeps_rate_and_lowers_reliability():
    u = d.update_member(_rec(handed_in=0))
    assert u.observed_rate is None and u.rate == 12 and u.reliability_bp == update_rate(9000, 0)
