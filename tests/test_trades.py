"""Trades and onboarding: an order goes only to groups with active members in its trade, and only those
members get a number; a new SHG and its members join pending and become active with their PIN."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import trades
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Event, Member
from paaludar.seed import EMBROIDERERS, seed

DAY = "2026-11-25"
OBA = "SIM-CLF-01:office-bearer"


@pytest.fixture(scope="module")
def c():
    seed()
    return TestClient(app)


def _split(c, product, trade, qty=2_000):
    r = c.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": product,
                                "trade": trade, "quantity": qty, "price_per_piece": rupees(48),
                                "material_per_piece": rupees(18), "due": "2026-12-15"})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    assert c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)}).status_code == 200
    r = c.post(f"/orders/{oid}/split", json={"today": DAY})
    assert r.status_code == 200, r.text
    return oid, c.get(f"/orders/{oid}").json()


def test_trade_is_guessed_from_the_product():
    assert trades.guess("Cotton shopping bags 14 x 16") == "tailoring"
    assert trades.guess("Kasuti embroidered cotton bags") == "embroidery"  # embroiderers, not only tailors
    assert trades.guess("Mango pickle, 200 g jars") == "food"
    assert trades.guess("Bamboo baskets") == "crafts"
    assert trades.guess("Ilkal handloom sarees") == "weaving"
    assert trades.guess("Office chairs") is None  # the office bearer picks


def test_a_bag_order_leaves_the_food_group_out(c):
    oid, o = _split(c, "cotton shopping bags", "tailoring")
    assert {s["group"] for s in o["shares"]} == {"SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04"}
    v = c.get(f"/dashboard/federation?order_id={oid}&day={DAY}").json()
    assert v["order"]["trade"] == "tailoring"
    assert v["split"]["left_out"] == [{"id": "SIM-SHG-05", "name": "Annapoorna SHG"}]
    assert "Annapoorna SHG left out: no active member does tailoring and stitched goods" in v["split"]["notes"]


def test_a_pickle_order_goes_only_to_the_food_group(c):
    _, o = _split(c, "mango pickle, 200 g jars", "food", qty=3_000)
    assert [s["group"] for s in o["shares"]] == ["SIM-SHG-05"]


def test_only_members_in_the_trade_get_a_number(c):
    oid, o = _split(c, "kasuti embroidered stoles", "embroidery", qty=300)
    assert [s["group"] for s in o["shares"]] == ["SIM-SHG-01"]
    c.post(f"/orders/{oid}/split/approve", json={"approver": OBA})
    r = c.post(f"/orders/{oid}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M01", "today": DAY})
    assert r.status_code == 200, r.text
    assert set(r.json()) == set(EMBROIDERERS)


def test_a_trade_nobody_does_is_refused(c):
    r = c.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "handloom sarees",
                                "trade": "weaving", "quantity": 100, "price_per_piece": rupees(900),
                                "material_per_piece": rupees(400), "due": "2026-12-15"})
    oid = r.json()["id"]
    r = c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    assert r.status_code == 409 and "handloom weaving" in r.json()["detail"]
    bad = c.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "B", "product": "bags", "trade": "plumbing",
                                  "quantity": 1, "price_per_piece": 1, "material_per_piece": 1, "due": "2026-12-15"})
    assert bad.status_code == 400


LEADER = {"id": "kn-mnd-0451-m01", "name": "Gowramma K", "phone": "98450 11111", "language": "kn",
          "trades": ["tailoring"], "declared_rate": 22, "consent": True}
NEW_GROUP = {"federation_id": "SIM-CLF-01", "id": "kn-mnd-0451", "name": "Sri Gowri SHG", "village": "Keragodu",
             "checks_per_day": 150, "leader": LEADER, "leader_password": "gowri-temp-1", "actor": OBA}


def test_a_new_shg_and_its_members_join_pending_and_activate_with_their_pin(c):
    r = c.post("/groups", json=NEW_GROUP)
    assert r.status_code == 200, r.text
    assert r.json()["group"] == "KN-MND-0451" and r.json()["leader"] == "KN-MND-0451-M01"  # LokOS IDs, upper case
    assert c.post("/groups", json=NEW_GROUP | {"leader": LEADER | {"id": "KN-MND-0451-M09"}}).status_code == 409

    member = {"id": "KN-MND-0451-M02", "name": "Sakamma", "phone": "9845022222", "language": "kn",
              "trades": ["tailoring", "embroidery"], "declared_rate": 18, "upi_id": "sakamma@testupi", "actor": "KN-MND-0451-M01"}
    path = "/groups/KN-MND-0451/members"
    assert c.post(path, json=member).status_code == 409  # no consent, not added
    assert c.post(path, json=member | {"consent": True, "actor": "SIM-SHG-01-M01"}).status_code == 409  # not her leader
    r = c.post(path, json=member | {"consent": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending" and r.json()["paid_to"]
    assert c.post(path, json=member | {"consent": True}).status_code == 409  # the same LokOS ID twice

    g = next(x for x in c.get("/groups").json() if x["id"] == "KN-MND-0451")
    assert g["members"] == 2 and g["pending"] == 2 and g["trades"] == []  # nobody active yet

    # nobody active: a new bag order leaves the group out
    _, o = _split(c, "cloth bags", "tailoring")
    assert "KN-MND-0451" not in {s["group"] for s in o["shares"]}

    # her leader sets her own PIN; Sakamma keys hers on her leader's phone
    for mid in ("KN-MND-0451-M01", "KN-MND-0451-M02"):
        r = c.post(f"/members/{mid}/pin", json={"pin": "4821", "actor": "KN-MND-0451-M01"})
        assert r.status_code == 200, r.text
    v = c.get("/groups/KN-MND-0451/members").json()
    assert [m["status"] for m in v["members"]] == ["active", "active"]
    assert v["group"]["trades"] == ["tailoring", "embroidery"]

    _, o = _split(c, "cloth bags", "tailoring")
    assert next(s for s in o["shares"] if s["group"] == "KN-MND-0451")["proposed"] > 0

    # the log names who was added, never her phone number or account
    with SessionLocal() as s:
        added = [e.payload for e in s.scalars(select(Event).where(Event.kind == "member.added"))]
        assert {p["member"] for p in added} >= {"KN-MND-0451-M01", "KN-MND-0451-M02"}
        dump = json.dumps([e.payload for e in s.scalars(select(Event))])
        assert "9845022222" not in dump and "sakamma@testupi" not in dump
        assert s.get(Member, "KN-MND-0451-M02").phone == "+919845022222"
