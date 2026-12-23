"""O-07: work accepted on one order is not promised again on another."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar.api.main import app
from paaludar.core.capacity import owed_by
from paaludar.core.money import BP
from paaludar.core.progress import MemberProgress, plan_moves
from paaludar.db import SessionLocal
from paaludar.models import Assignment
from paaludar.seed import seed

TODAY = "2026-12-01"
FED = "SIM-CLF-01"


def test_owed_by():
    ten = 10 * BP
    assert owed_by(5, ten, []) == 0
    assert owed_by(5, ten, [(5, 30), (2, 10)]) == 40  # due in time: all of it
    assert owed_by(5, ten, [(20, 100)]) == 0  # fits entirely afterwards
    assert owed_by(5, ten, [(8, 50)]) == 20  # 3 days after ours make 30; 20 must be made now
    assert owed_by(5, ten, [(8, 20), (10, 40)]) == 10  # two later orders compete for the same later days
    assert owed_by(0, ten, [(0, 7)]) == 7


def test_moves_skip_someone_busy_elsewhere():
    late = MemberProgress("a", committed=100, made=0, days_reported=0, prior_rate=10)
    free = MemberProgress("b", committed=10, made=0, days_reported=0, prior_rate=20)
    assert plan_moves([late, free], 5).moves
    busy = MemberProgress("b", committed=10, made=0, days_reported=0, prior_rate=20, elsewhere=90)
    assert not plan_moves([late, busy], 5).moves


@pytest.fixture
def c():
    seed()
    return TestClient(app)


def make(c, qty, due="2026-12-15", upto="approve"):
    oid = c.post("/orders", json={"federation_id": FED, "buyer": "B", "product": "cloth bag", "quantity": qty,
                                  "price_per_piece": 4800, "material_per_piece": 1800, "due": due}).json()["id"]
    c.post(f"/orders/{oid}/quote", json={"daily_wage": 40000}).raise_for_status()
    split = c.post(f"/orders/{oid}/split", json={"today": TODAY}).json()
    if upto == "approve":
        c.post(f"/orders/{oid}/split/approve", json={"approver": f"{FED}:ob"}).raise_for_status()
    return oid, split


def caps(c, oid):
    return {g["group"]: g["capacity"] for g in c.get(f"/orders/{oid}").json()["shares"]}


def members(oid):
    with SessionLocal() as s:
        return {a.member_id: (a.capacity, a.proposed) for a in s.scalars(select(Assignment).where(Assignment.order_id == oid))}


def test_an_approved_order_uses_up_capacity(c):
    a, first = make(c, 60_000)
    assert first["unplaced"] > 0  # it takes everything the groups have
    b, second = make(c, 1000, upto="propose")
    assert sum(second["shares"].values()) <= 4 and second["unplaced"] >= 896  # rounding only
    assert any(f"order {a}" in n for n in second["notes"])


def test_member_split_keeps_the_total_within_what_she_can_make(c):
    g, lead = "SIM-SHG-01", "SIM-SHG-01-M01"
    a, _ = make(c, 4000)
    before = caps(c, a)[g]
    c.post(f"/orders/{a}/groups/{g}/split", json={"leader": lead, "today": TODAY}).raise_for_status()
    mine = members(a)
    b, _ = make(c, 4000)
    assert caps(c, b)[g] < before
    c.post(f"/orders/{b}/groups/{g}/split", json={"leader": lead, "today": TODAY}).raise_for_status()
    for mid, (room, asked) in members(b).items():
        assert room == mine[mid][0] - mine[mid][1] and asked <= room


def test_a_far_off_order_does_not_block_a_near_one(c):
    alone, _ = make(c, 1000, upto="propose")
    free = caps(c, alone)
    make(c, 4000, due="2027-03-31")
    near, _ = make(c, 1000, upto="propose")
    assert caps(c, near) == free


def test_two_orders_proposed_together_cannot_both_be_approved(c):
    a, _ = make(c, 5000, upto="propose")
    b, _ = make(c, 5000, upto="propose")
    ok = {"approver": f"{FED}:ob"}
    assert c.post(f"/orders/{a}/split/approve", json=ok).status_code == 200
    r = c.post(f"/orders/{b}/split/approve", json=ok)
    assert r.status_code == 409 and "propose the split again" in r.json()["detail"]
    c.post(f"/orders/{b}/split", json={"today": TODAY}).raise_for_status()
    assert c.post(f"/orders/{b}/split/approve", json=ok).status_code == 200
