"""Week 3, delivery, against Postgres: handovers to the leader, the buyer's receipt, closing each
group, and what that does to rates, reliability and the order's status."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Group, Member
from paaludar.seed import seed

START = date(2026, 11, 25)
GROUPS = ["SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04"]
G = GROUPS[0]
LEADER, M02, M03, M05 = (f"{G}-M0{i}" for i in (1, 2, 3, 5))
FED = "SIM-CLF-01:office-bearer"


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 10_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": FED})
    for g in GROUPS:
        client.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": START.isoformat()})
    for a in client.get(f"/orders/{oid}").json()["assignments"]:
        client.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    for d in range(3):  # M03 reports three working days
        client.post(f"/orders/{oid}/checkins", json={"member_id": M03, "day": (START + timedelta(days=d)).isoformat(), "made": 20})
    client.oid = oid
    return client


def _order(c):
    return c.get(f"/orders/{c.oid}").json()


def _committed(c, group):
    return {a["member"]: a["accepted"] for a in _order(c)["assignments"] if a["member"].startswith(group)}


def _rates(member_id):
    with SessionLocal() as s:
        m = s.get(Member, member_id)
        return m.measured_rate, m.reliability_bp


def test_only_the_leader_records_handovers(c):
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 10, "leader": M03})
    assert r.status_code == 409 and "leader" in r.json()["detail"]
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 11, "leader": LEADER})
    assert r.status_code == 409


def test_receipt_needs_every_handover(c):
    c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 10, "leader": LEADER})
    r = c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": 10, "accepted": 10, "actor": FED})
    assert r.status_code == 409 and "handover not recorded" in r.json()["detail"]


def test_receipt_then_correction_then_close(c):
    committed = _committed(c, G)
    share = next(x["proposed"] for x in _order(c)["shares"] if x["group"] == G)
    for m, n in committed.items():
        handed = n - 30 if m == M05 else n  # M05 fell short without reporting an absence
        passed = handed - 4 if m == M03 else handed  # the leader sent 4 of M03's back for rework
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": handed, "passed": passed, "leader": LEADER})
    passed_total = sum(committed.values()) - 30 - 4
    sent = min(passed_total, share)
    r = c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={
        "day": "2026-12-14", "sent": sent, "accepted": sent - 12, "tagged": {M02: 5}, "buyer_ref": "GRN-0042", "actor": FED})
    assert r.status_code == 200, r.text
    rows = {x["member"]: x for x in r.json()["members"]}
    assert sum(x["paid"] for x in rows.values()) == sent - 12
    assert rows[M03]["checked_in"] == 60 and rows[M03]["passed"] == committed[M03] - 4

    # a re-count before closing re-works the paid pieces
    before = rows[M02]["paid"]
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": committed[M02],
                                                   "passed": committed[M02] - 2, "leader": LEADER})
    assert r.status_code == 200 and r.json()["paid"] <= before

    rate_before, rel_before = _rates(M03)
    r = c.post(f"/orders/{c.oid}/groups/{G}/close", json={"actor": FED})
    assert r.status_code == 200 and r.json()["order_status"] == "in_production"  # other groups still out
    upd = {u["member_id"]: u for u in r.json()["members"]}
    assert upd[M03]["observed_rate"] == round(committed[M03] / 3)  # finished in her 3 reported days
    assert _rates(M03)[0] == upd[M03]["rate"] != rate_before
    assert upd[M05]["order_reliability_bp"] < 10_000

    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 1, "passed": 1, "leader": LEADER})
    assert r.status_code == 409 and "closed" in r.json()["detail"]
    with SessionLocal() as s:
        assert s.get(Group, G).delivered_orders == 7  # seeded with 6


def test_absence_is_excused(c):
    c2 = c.post("/calls", json={"flow": "checkin", "member_id": f"{GROUPS[1]}-M02", "order_id": c.oid,
                                "day": START.isoformat()}).json()["call"]
    for keys in ("*", "7#", "1"):
        c.post(f"/calls/{c2}/input", json={"digits": keys})
    g = GROUPS[1]
    for m, n in _committed(c, g).items():
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": n - 20 if m == f"{g}-M02" else n,
                                                   "passed": n - 20 if m == f"{g}-M02" else n, "leader": f"{g}-M01"})
    report = c.get(f"/orders/{c.oid}/groups/{g}/delivery").json()
    sent = min(sum(x["passed"] for x in report["members"]),
               next(x["proposed"] for x in _order(c)["shares"] if x["group"] == g))
    c.post(f"/orders/{c.oid}/groups/{g}/receipt", json={"day": "2026-12-14", "sent": sent, "accepted": sent, "actor": FED})
    upd = {u["member_id"]: u for u in c.post(f"/orders/{c.oid}/groups/{g}/close", json={"actor": FED}).json()["members"]}
    assert upd[f"{g}-M02"]["excused"] == 20 and upd[f"{g}-M02"]["order_reliability_bp"] == 10_000


def test_order_is_delivered_when_every_group_is_closed(c):
    for g in GROUPS[2:]:
        for m, n in _committed(c, g).items():
            c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": n, "passed": n, "leader": f"{g}-M01"})
        share = next(x["proposed"] for x in _order(c)["shares"] if x["group"] == g)
        c.post(f"/orders/{c.oid}/groups/{g}/receipt", json={"day": "2026-12-14", "sent": share, "accepted": share, "actor": FED})
        r = c.post(f"/orders/{c.oid}/groups/{g}/close", json={"actor": FED})
    assert r.json()["order_status"] == "delivered"
    assert c.get("/ledger/verify").json()["intact"]


def test_payout_statements_from_closed_delivery(c):
    r = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": M02})
    assert r.status_code == 409 and "leader" in r.json()["detail"]
    r = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 1000})
    assert r.status_code == 200, r.text
    p = r.json()
    report = c.get(f"/orders/{c.oid}/groups/{G}/delivery").json()
    accepted, handed = report["receipt"]["accepted"], sum(x["handed_in"] for x in report["members"])
    assert p["received"] == accepted * rupees(48) and p["material"] == handed * rupees(18)
    after_costs = p["received"] - p["material"] - p["overhead"]
    assert p["group_fund"] == round(after_costs / 10) and p["labour_pool"] == after_costs - p["group_fund"]
    st = {x["member"]: x for x in p["statements"]}
    assert sum(x["share"] for x in st.values()) == p["labour_pool"]
    assert st[M03]["not_paid"] >= 4  # the 4 the leader sent back, plus her part of untagged rejects
    per_piece = {x["share"] * 1000 // x["paid_pieces"] for x in st.values() if x["paid_pieces"]}
    assert max(per_piece) - min(per_piece) <= 1000 // min(x["paid_pieces"] for x in st.values() if x["paid_pieces"])

    smaller_fund = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 500}).json()
    assert smaller_fund["labour_pool"] > p["labour_pool"] and len(smaller_fund["statements"]) == len(st)
    assert c.get(f"/orders/{c.oid}/groups/{GROUPS[1]}/payout").status_code == 404
    assert c.get("/ledger/verify").json()["intact"]
