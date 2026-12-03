"""One order walked from costing to payment the way the dashboard drives it: each screen says which
step a group is on and who acts next, and members act only through their calls (played here in
English through the same call flow). Against Postgres with the simulated payer."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import alerts, production
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Order, Transfer
from paaludar.seed import SIM_PIN, seed

DAY = date(2026, 11, 25)
G = "SIM-SHG-01"
LEADER, FED = f"{G}-M01", "SIM-CLF-01:office-bearer"


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    client.oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 400,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    return client


def _fed(c, day=DAY):
    return c.get("/dashboard/federation", params={"order_id": c.oid, "day": day.isoformat()}).json()


def _leader(c, day=DAY):
    return c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": day.isoformat()}).json()


def _stage(c, day=DAY):
    return _leader(c, day)["stage"]["stage"]


def _play(c, member, flow, keys, ref=None, day=DAY):
    turn = c.post("/calls", json={"flow": flow, "member_id": member, "order_id": c.oid, "ref_id": ref,
                                  "day": day.isoformat(), "language": "en"}).json()
    assert "call" in turn, turn
    for k in keys:
        turn = c.post(f"/calls/{turn['call']}/input", json={"digits": k}).json()
    assert turn["done"], turn
    return turn


def test_before_the_split_only_the_federation_acts(c):
    v = _fed(c)
    assert v["stage"]["stage"] == "cost" and v["quote"] is None and v["steps"][0] == "cost"
    q = c.post(f"/orders/{c.oid}/quote", json={"daily_wage": rupees(400)})
    assert q.status_code == 200
    v = _fed(c)
    assert v["stage"]["stage"] == "split" and v["quote"]["buyer_price_per_piece"] == rupees(48)
    c.post(f"/orders/{c.oid}/split", json={"today": DAY.isoformat()})
    v = _fed(c)
    assert v["stage"]["stage"] == "approve" and v["split"]["days"] > 0
    assert all(g["capacity"] >= g["share"] for g in v["groups"])
    c.post(f"/orders/{c.oid}/split/approve", json={"approver": FED})
    assert _fed(c)["stage"] is None  # from here each group has its own step
    assert _stage(c) == "share"


def test_members_answer_on_their_calls_in_english(c):
    c.post(f"/orders/{c.oid}/groups/{G}/split", json={"leader": LEADER, "today": DAY.isoformat()})
    v = _leader(c)
    assert v["stage"]["stage"] == "asking" and v["stage"]["who"] == "members"
    asked = [m for m in v["members"] if m["assignment"]]
    for m in asked:
        call = next(x for x in m["calls"] if x["flow"] == "accept")
        turn = _play(c, m["id"], "accept", ["1"], ref=call["ref"])
        assert "piece" in turn["say"].lower()  # English, though the group speaks Kannada
    assert _stage(c) == "making"
    assert {x["flow"] for x in _leader(c)["members"][1]["calls"]} == {"checkin"}


def test_handovers_then_the_federation_records_the_receipt_and_closes(c):
    v = _leader(c)
    working = [m for m in v["members"] if m["assignment"] and m["assignment"]["accepted"]]
    for m in working[:-1]:
        n = m["assignment"]["accepted"]
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m["id"], "handed_in": n, "passed": n, "leader": LEADER})
    assert _leader(c)["stage"]["handovers_missing"] == [working[-1]["name"]]
    # her check-ins stop once she hands in; she is done, not short (screens, the leader's morning call, moves)
    late = date(2026, 12, 10)
    v = _leader(c, late)
    done = [m for m in v["members"] if m["handed_in"]]
    assert done and all(m["short"] == 0 and m["made"] == m["handed_in"]["handed_in"] for m in done)
    with SessionLocal() as s:
        o = s.get(Order, c.oid)
        behind = {it["member"] for it in alerts.pending(s, o, G, late) if it["kind"] == "behind"}
        assert not behind & {m["id"] for m in done}
        moved = {t.from_member for t in production.propose_moves(s, o, late)} | {
            t.to_member for t in s.scalars(select(Transfer).where(Transfer.order_id == o.id))}
        assert not moved & {m["id"] for m in done}
        s.rollback()
    last = working[-1]["assignment"]["accepted"]
    c.post(f"/orders/{c.oid}/handovers", json={"member_id": working[-1]["id"], "handed_in": last, "passed": last,
                                                 "leader": LEADER})
    g = next(x for x in _fed(c)["groups"] if x["id"] == G)
    assert g["stage"]["stage"] == "receipt" and g["stage"]["who"] == "federation"
    assert g["passed"] == sum(m["assignment"]["accepted"] for m in working)
    c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": g["passed"],
                                                        "accepted": g["share"], "actor": FED})
    assert _stage(c) == "close"
    c.post(f"/orders/{c.oid}/groups/{G}/close", json={"actor": FED})
    assert _stage(c) == "prepare" and _leader(c)["delivery"]["closed"]


def test_the_leader_prepares_the_payout_and_members_vote_on_their_calls(c):
    c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 1000})
    assert _stage(c) == "open_vote"
    c.post(f"/orders/{c.oid}/groups/{G}/payout/vote", json={"leader": LEADER})
    assert _stage(c) == "voting"
    for m in _leader(c)["members"]:
        call = next((x for x in m["calls"] if x["flow"] == "statement"), None)
        if call is None or _stage(c) != "voting":
            continue
        _play(c, m["id"], "statement", [SIM_PIN, "1"], ref=call["ref"])
    assert _stage(c) == "release"
    assert not any(x["flow"] == "statement" for m in _leader(c)["members"] for x in m["calls"])


def test_release_after_the_buyer_pays(c):
    p = c.get(f"/orders/{c.oid}/groups/{G}/payout").json()
    c.post(f"/orders/{c.oid}/buyer-payments", json={"actor": FED, "amount": p["received"], "ref": "UTR1"})
    c.post(f"/orders/{c.oid}/groups/{G}/payout/release", json={"actor": FED})
    assert _stage(c) in ("paid", "paying")  # paying: a simulated failure is waiting for a retry
    assert _leader(c)["stage"]["step"] == "paid"
