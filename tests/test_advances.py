"""D4 (provisional): an advance for material, against Postgres with the simulated payer. The rule that
matters: it is repaid out of the payout's material line, so no member's share changes because of it."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.core.payout import MemberWork, plan_payout
from paaludar.db import SessionLocal
from paaludar.models import Event
from paaludar.seed import seed

START = date(2026, 11, 25)
G, G4 = "SIM-SHG-01", "SIM-SHG-04"  # SIM-SHG-04's seeded account fails in the simulated payer
LEADER, M02, M05 = f"{G}-M01", f"{G}-M02", f"{G}-M05"
FED = "SIM-CLF-01:office-bearer"
MATERIAL = rupees(18)


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": MATERIAL, "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": FED})
    for g in (G, G4):
        client.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": START.isoformat()})
    for a in client.get(f"/orders/{oid}").json()["assignments"]:
        if a["member"].startswith((G, G4)):
            client.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    client.oid = oid
    return client


def _committed(c, group):
    return {a["member"]: a["accepted"] for a in c.get(f"/orders/{c.oid}").json()["assignments"]
            if a["member"].startswith(group)}


def _offer(c, group, amount, actor=FED):
    return c.post(f"/orders/{c.oid}/groups/{group}/advance", json={"actor": actor, "amount": amount})


def _answer(c, group, accept, leader=None):
    return c.post(f"/orders/{c.oid}/groups/{group}/advance/answer",
                  json={"leader": leader or f"{group}-M01", "accept": accept})


def test_only_the_federation_offers_up_to_the_material_for_accepted_pieces(c):
    cap = sum(_committed(c, G).values()) * MATERIAL
    assert _offer(c, G, 1000, actor=LEADER).status_code == 409
    assert _offer(c, G, cap + 1).status_code == 409
    assert _offer(c, G, 0).status_code == 409
    r = _offer(c, G, cap)
    assert r.status_code == 200 and r.json()["cap"] == cap and r.json()["advance"]["status"] == "offered"
    assert _offer(c, G, 100).status_code == 409  # one at a time
    assert _answer(c, G, True, leader=M02).status_code == 409  # only her leader answers
    assert r.json()["can_offer"] is False


def test_declined_then_offered_again_then_paid_to_the_group(c):
    assert _answer(c, G, False).json()["advance"]["status"] == "declined"
    assert _answer(c, G, True).status_code == 409  # nothing waiting
    cap = sum(_committed(c, G).values()) * MATERIAL
    _offer(c, G, cap)
    a = _answer(c, G, True).json()["advance"]
    assert a["status"] == "accepted" and a["paid"] == "processed" and a["to"].startswith("XXXX")
    with SessionLocal() as s:
        sent = s.scalars(select(Event).where(Event.kind == "advance.transfer")).all()[-1].payload
    assert sent["amount"] == cap and sent["to"] == a["to"] and "77000001" not in str(sent)  # masked only


def test_a_failed_payment_is_retried_by_the_federation(c):
    _offer(c, G4, rupees(1000))
    a = _answer(c, G4, True).json()["advance"]
    assert a["paid"] == "failed" and "closed" in a["reason"]
    retry = f"/orders/{c.oid}/groups/{G4}/advance/retry"
    assert c.post(retry, json={"actor": f"{G4}-M01"}).status_code == 409
    c.put(f"/groups/{G4}/payout-account", json={"actor": FED, "bank_account": "770000041234", "ifsc": "SIMB0000001"})
    assert c.post(retry, json={"actor": FED}).json()["advance"]["paid"] == "processed"
    assert c.post(retry, json={"actor": FED}).status_code == 409  # paid: nothing to retry


def test_repaid_from_material_so_no_share_changes(c):
    committed = _committed(c, G)
    for m, n in committed.items():
        handed = n - 30 if m == M05 else n  # material for 30 pieces is never charged
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": handed, "passed": handed, "leader": LEADER})
    sent = sum(committed.values()) - 30
    c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": sent, "accepted": sent, "actor": FED})
    c.post(f"/orders/{c.oid}/groups/{G}/close", json={"actor": FED})
    c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 1000})
    report = c.get(f"/orders/{c.oid}/groups/{G}/payout").json()
    material = sent * MATERIAL
    assert report["material"] == material
    assert report["advance"]["outstanding_inr"] == "540"  # 30 pieces x Rs 18, owed by the group, not by members

    # the payout with no advance at all, from the same numbers: every share, the fund and the pool match
    without = plan_payout(received=report["received"], material=material, overhead=report["overhead"],
                          group_fund_bp=1000, work=[MemberWork(ln["member"], ln["made"], ln["paid_pieces"])
                                                    for ln in report["statements"]])
    assert {st.member_id: st.share for st in without.statements} == {ln["member"]: ln["share"] for ln in report["statements"]}
    assert (without.group_fund, without.labour_pool) == (report["group_fund"], report["labour_pool"])
    with SessionLocal() as s:
        prepared = s.scalars(select(Event).where(Event.kind == "payout.prepared")).all()[-1].payload
    assert prepared["advance_repaid"] == material


def test_no_offer_once_the_group_has_delivered(c):
    c.post(f"/orders/{c.oid}/groups/{G}/payout/vote", json={"leader": LEADER})
    v = c.get("/dashboard/federation", params={"order_id": c.oid, "day": "2026-12-14"}).json()
    g = next(x for x in v["groups"] if x["id"] == G)
    assert g["advance"]["can_offer"] is False and g["advance"]["advance"]["status"] == "accepted"
    lv = c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": "2026-12-14"}).json()
    assert lv["advance"]["advance"]["outstanding_inr"] == "540"
