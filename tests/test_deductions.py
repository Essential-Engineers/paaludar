"""O-20: the buyer pays less than a group's accepted pieces are worth. The federation records it for that
group, its payout is worked out again, and the members vote again: nobody is paid on numbers they
didn't hear. Against Postgres with the simulated payer."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import payouts
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.core.payout import Vote
from paaludar.db import SessionLocal
from paaludar.models import Event, Order, Payout
from paaludar.seed import seed

START = date(2026, 11, 25)
G, G2 = "SIM-SHG-01", "SIM-SHG-02"
LEADER, FED = f"{G}-M01", "SIM-CLF-01:office-bearer"


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": FED})
    client.post(f"/orders/{oid}/groups/{G}/split", json={"leader": LEADER, "today": START.isoformat()})
    accepted = {}
    for a in client.get(f"/orders/{oid}").json()["assignments"]:
        if a["member"].startswith(G):
            client.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
            accepted[a["member"]] = a["proposed"]
    for m, n in accepted.items():
        client.post(f"/orders/{oid}/handovers", json={"member_id": m, "handed_in": n, "passed": n, "leader": LEADER})
    sent = sum(accepted.values())
    client.post(f"/orders/{oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": sent, "accepted": sent, "actor": FED})
    client.post(f"/orders/{oid}/groups/{G}/close", json={"actor": FED})
    client.oid, client.worth = oid, sent * rupees(48)
    return client


def _deduct(c, amount, reason="late delivery penalty", actor=FED, group=G):
    return c.post(f"/orders/{c.oid}/groups/{group}/buyer-deduction",
                  json={"actor": actor, "amount": amount, "reason": reason})


def _approve(oid):
    with SessionLocal() as s:
        o = s.get(Order, oid)
        p = s.scalars(select(Payout).where(Payout.order_id == oid, Payout.group_id == G)).one()
        if p.status == "draft":
            payouts.open_vote(s, o, G, LEADER)
        for line in p.lines:
            if p.status != "voting":
                break
            payouts.mark_heard(s, line, via="test")
            payouts.record_vote(s, line, Vote.APPROVE, via="test")
        s.commit()


def _group(c):
    v = c.get("/dashboard/federation", params={"order_id": c.oid, "day": "2026-12-16"}).json()
    return next(x for x in v["groups"] if x["id"] == G)


def test_only_the_federation_records_a_deduction_for_a_group_that_delivered(c):
    assert _deduct(c, rupees(10), actor=LEADER).status_code == 409
    assert _deduct(c, rupees(10), group=G2).status_code == 409  # hasn't delivered
    assert _deduct(c, rupees(10), reason=" ").status_code == 409
    assert _deduct(c, c.worth + 1).status_code == 409
    assert _deduct(c, 0).status_code == 409


def test_an_approved_payout_goes_back_to_the_members_with_lower_numbers(c):
    before = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 1000}).json()
    _approve(c.oid)
    assert c.get(f"/orders/{c.oid}/groups/{G}/payout").json()["status"] == "approved"
    assert _group(c)["payout"]["short_inr"] != "0"  # the buyer hasn't paid yet

    after = _deduct(c, rupees(500)).json()
    assert after["status"] == "draft" and after["received"] == before["received"] - rupees(500)
    assert after["group_fund"] + after["labour_pool"] == before["group_fund"] + before["labour_pool"] - rupees(500)
    assert all(st["vote"] is None and not st["heard"] for st in after["statements"])
    assert after["deductions"] == [{"amount_inr": "500", "reason": "late delivery penalty"}]
    with SessionLocal() as s:
        reopened = s.scalars(select(Event).where(Event.kind == "payout.reopened")).one().payload
    assert reopened["was"] == "approved" and reopened["votes_dropped"] > 0
    assert _group(c)["deducted_inr"] == "500"


def test_the_buyer_s_lower_payment_covers_the_new_numbers_and_release_goes_ahead(c):
    p = c.get(f"/orders/{c.oid}/groups/{G}/payout").json()
    assert p["received"] == c.worth - rupees(500)
    c.post(f"/orders/{c.oid}/buyer-payments", json={"actor": FED, "amount": p["received"] - rupees(100), "ref": "UTR1"})
    assert _group(c)["payout"]["short_inr"] == "100"  # shown before anyone tries to release
    c.post(f"/orders/{c.oid}/buyer-payments", json={"actor": FED, "amount": rupees(100), "ref": "UTR2"})
    assert _group(c)["payout"]["short_inr"] == "0"
    _approve(c.oid)
    r = c.post(f"/orders/{c.oid}/groups/{G}/payout/release", json={"actor": FED})
    assert r.status_code == 200, r.text
    r = _deduct(c, rupees(10))
    assert r.status_code == 409 and "released" in r.json()["detail"]
