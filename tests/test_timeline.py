"""What happened today: the federation sees the whole order, a leader only her group, and neither
sees a payload: no phone numbers, accounts, references or why someone is away."""

from datetime import datetime

import pytest

from paaludar import timeline
from paaludar.core.money import rupees
from paaludar.core.schedule import IST
from paaludar.seed import seed
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin

TODAY = datetime.now(IST).date()  # events are filed under the India date they were logged
G1, G3 = "SIM-SHG-01", "SIM-SHG-03"


@pytest.fixture(scope="module")
def oid(real_auth):
    seed()
    ob = signin(OB)
    o = ob.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2027-03-15"}).json()["id"]
    assert ob.post(f"/orders/{o}/quote", json={"daily_wage": rupees(400)}).status_code == 200
    assert ob.post(f"/orders/{o}/split", json={"today": TODAY.isoformat()}).status_code == 200
    assert ob.post(f"/orders/{o}/split/approve", json={}).status_code == 200
    for phone, g in ((LEAD1, G1), (LEAD3, G3)):
        assert signin(phone).post(f"/orders/{o}/groups/{g}/split", json={"today": TODAY.isoformat()}).status_code == 200
    asked = [a for a in ob.get(f"/orders/{o}").json()["assignments"] if a["member"].startswith(G1)]
    for a in asked[:3]:
        assert ob.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]}).status_code == 200
    assert ob.post(f"/assignments/{asked[3]['id']}/respond", json={"accept": 0}).status_code == 200
    r = signin(LEAD1).post(f"/orders/{o}/absences", json={
        "member_id": asked[0]["member"], "start": TODAY.isoformat(), "days": 2, "reason": "family event"})
    assert r.status_code == 200, r.text
    return o


def _texts(rows):
    return [r["text"] for r in rows]


def test_the_federation_sees_every_group(oid):
    rows = signin(OB).get("/dashboard/federation/today", params={"order_id": oid, "day": TODAY}).json()
    texts = _texts(rows)
    assert "The order was entered: 4,000 pieces of cloth bag for Simulated Buyer." in texts
    assert "The federation approved the split across groups." in texts
    assert any(t.startswith("Sri Lakshmi SHG's share of") for t in texts)
    assert any(t.startswith("Durga Mahila SHG's share of") for t in texts)
    assert "In Sri Lakshmi SHG, 4 members answered their numbers: 3 said yes and 1 said no." in texts
    assert [r["at"] for r in rows] == sorted(r["at"] for r in rows)  # oldest first
    assert signin(VIEWER).get("/dashboard/federation/today", params={"order_id": oid, "day": TODAY}).status_code == 200


def test_a_leader_sees_only_her_group(oid):
    lead = signin(LEAD1)
    rows = lead.get("/dashboard/leader/today", params={"order_id": oid, "group_id": G1, "day": TODAY}).json()
    texts = _texts(rows)
    assert any(t.startswith("Sri Lakshmi SHG's share of") for t in texts)
    assert not any("Durga" in t for t in texts)
    assert not any(t.startswith("The order was entered") or "approved the split" in t for t in texts)
    assert {r["group"] for r in rows} == {G1}
    away = [t for t in texts if "will be away" in t]
    assert len(away) == 1 and "for 2 days" in away[0]


def test_a_leader_cannot_read_another_group_or_the_whole_order(oid):
    lead = signin(LEAD1)
    assert lead.get("/dashboard/leader/today", params={"order_id": oid, "group_id": G3, "day": TODAY}).status_code == 403
    assert lead.get("/dashboard/federation/today", params={"order_id": oid, "day": TODAY}).status_code == 403
    assert lead.get("/dashboard/leader/today", params={"order_id": oid, "day": TODAY}).status_code == 422


def test_no_payload_leaves_the_server(oid):
    ob = signin(OB)
    for path, params in (("/dashboard/federation/today", {}), ("/dashboard/leader/today", {"group_id": G1})):
        r = ob.get(path, params={"order_id": oid, "day": TODAY, **params})
        assert r.status_code == 200
        body = r.text
        for secret in ("+91", "@", "family event", "actor", "payload", "csrf", "SIM-SHG-01-M"):
            assert secret not in body, (path, secret)
        assert all(set(row) == {"at", "group", "text"} for row in r.json())


def test_another_day_is_empty(oid):
    day = TODAY.replace(year=TODAY.year - 1)
    assert signin(OB).get("/dashboard/federation/today", params={"order_id": oid, "day": day}).json() == []


def test_only_groups_with_pieces_are_counted():
    say = timeline.SENTENCES["order.split_proposed"]
    assert say(None, None, {"shares": {"a": 5, "b": 0}}) == "Paaludar split the order across 1 group."
    assert say(None, None, {"shares": {"a": 5, "b": 2}}) == "Paaludar split the order across 2 groups."
