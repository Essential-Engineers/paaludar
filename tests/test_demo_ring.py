"""The dashboard's "Ring her real phone" (PAALUDAR_DEMO only): a leader rings her own members, and
the call always goes to the configured test phone, never to a simulated member's number. Also the
leader adding her own payout account."""

import pytest
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin

from paaludar.api import main
from paaludar.core.money import rupees
from paaludar.db import settings
from paaludar.seed import seed

TEST_PHONE = "+919999900000"


@pytest.fixture
def demo(real_auth, monkeypatch):
    seed()
    monkeypatch.setattr(settings, "paaludar_demo", True)
    monkeypatch.setattr(settings, "demo_ring_to", TEST_PHONE)
    monkeypatch.setattr(settings, "exotel_app_id", "123")
    rung = []

    class Call:
        id, provider_sid, dialled = 1, "sid", TEST_PHONE

    def place_call(s, flow, member_id, order_id, day, ref_id=None, to=None):
        rung.append((flow, member_id, to))
        return Call()

    monkeypatch.setattr(main.telephony, "place_call", place_call)
    return rung


def test_a_leader_rings_only_the_test_phone(demo):
    ob = signin(OB)
    oid = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag",
                                   "quantity": 2_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18),
                                   "due": "2026-12-15"}).json()["id"]
    ob.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    ob.post(f"/orders/{oid}/split", json={"today": "2026-11-25"})
    assert ob.post(f"/orders/{oid}/split/approve", json={}).status_code == 200
    lead = signin(LEAD1)
    assert lead.get("/auth/me").json()["ring_real"] is True
    body = {"flow": "checkin", "member_id": "SIM-SHG-01-M02", "order_id": oid}
    r = lead.post("/calls/dial", json=body)
    assert r.status_code == 200, r.text
    assert demo == [("checkin", "SIM-SHG-01-M02", TEST_PHONE)]  # the test phone, not her simulated number
    assert lead.post("/calls/dial", json=body | {"member_id": "SIM-SHG-02-M02"}).status_code == 403  # not her member
    assert signin(VIEWER).post("/calls/dial", json=body).status_code == 403


def test_no_ring_button_outside_demo(demo, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", False)
    assert signin(OB).get("/auth/me").json()["ring_real"] is False


def test_the_leader_adds_her_own_upi(demo):
    lead = signin(LEAD1)
    r = lead.put("/members/SIM-SHG-01-M01/payout-account", json={"upi_id": "lakshmi@testupi"})
    assert r.status_code == 200, r.text


def test_the_dashboard_follows_a_call(demo):
    ob = signin(OB)
    oid = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag",
                                   "quantity": 2_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18),
                                   "due": "2026-12-15"}).json()["id"]
    ob.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    ob.post(f"/orders/{oid}/split", json={"today": "2026-11-25"})
    ob.post(f"/orders/{oid}/split/approve", json={})
    lead = signin(LEAD1)
    lead.post(f"/orders/{oid}/groups/SIM-SHG-01/split", json={"today": "2026-11-25"})
    a = next(x for x in ob.get(f"/orders/{oid}").json()["assignments"] if x["member"] == "SIM-SHG-01-M02")
    call = lead.post("/calls", json={"flow": "accept", "member_id": "SIM-SHG-01-M02", "order_id": oid, "ref_id": a["id"]}).json()["call"]
    r = lead.get(f"/calls/{call}/progress")
    assert r.status_code == 200 and r.json()["done"] is False and r.json()["say"]
    assert signin(LEAD3).get(f"/calls/{call}/progress").status_code == 403  # not her member


def test_the_page_carries_demo_controls_only_in_demo_mode(monkeypatch):
    """With PAALUDAR_DEMO off the served dashboard has no demo markup, styles or script at all."""
    from fastapi.testclient import TestClient

    c = TestClient(main.app)
    monkeypatch.setattr(settings, "paaludar_demo", True)
    on = c.get("/dashboard").text
    for piece in ('id="demo-bar"', "/auth/demo-users", "/calls/dial", "Play her call", "Ring her phone"):
        assert piece in on
    monkeypatch.setattr(settings, "paaludar_demo", False)
    off = c.get("/dashboard").text
    assert "demo" not in off.lower()
    for piece in ("/calls/dial", "/calls/${id}/input", "Play her call", "Ring her phone"):
        assert piece not in off
    assert "<main" in off and "EXTRAS" in off  # the product page itself is intact


def test_demo_routes_do_not_exist_outside_demo_mode(real_auth, monkeypatch):
    seed()
    monkeypatch.setattr(settings, "paaludar_demo", False)
    from fastapi.testclient import TestClient

    anon = TestClient(main.app)
    assert anon.get("/auth/demo-users").status_code == 404
    assert anon.post("/auth/demo-login", json={"user_id": 1}).status_code == 404
    ob = signin(OB)
    for path, body in (("/calls/dial", {"flow": "checkin", "member_id": "SIM-SHG-01-M02", "order_id": 1}),
                       ("/calls", {"flow": "checkin", "member_id": "SIM-SHG-01-M02", "order_id": 1})):
        assert ob.post(path, json=body).status_code == 404, path
    assert ob.get("/calls/1/progress").status_code == 404
