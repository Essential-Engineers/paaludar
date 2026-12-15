"""The judges' path, as real signed-in people (no trusted test principal): every button the demo
presses must be allowed for the role that presses it, and nothing more."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from paaludar.api.main import app
from paaludar.db import settings
from paaludar.seed import DEMO_PASSWORD

G, OB, LEAD3, LEAD1 = "SIM-SHG-03", "+919900000002", "+919000000021", "+919000000001"
DAY = date(2026, 12, 15)


def _demo_setup():
    spec = importlib.util.spec_from_file_location("demo_setup", Path(__file__).parents[1] / "scripts" / "demo_setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def signin(phone: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/auth/login", json={"phone": phone, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    return c


@pytest.fixture(scope="module")
def oid(real_auth):
    return _demo_setup().build("deciding", [G], today=DAY)


def ok(r, *codes):
    assert r.status_code in (codes or (200,)), f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text}"
    return r.json()


def call(c: TestClient, body: dict, *keys) -> dict:
    turn = ok(c.post("/calls", json=body))
    for k in keys:
        turn = ok(c.post(f"/calls/{turn['call']}/input", json={"digits": k}))
    return turn


def test_vote_release_and_a_failed_payment_fixed(oid, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", True)
    lead, ob = signin(LEAD3), signin(OB)
    view = ok(lead.get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": DAY.isoformat()}))
    assert view["group"]["id"] == G
    report = ok(lead.get(f"/orders/{oid}/groups/{G}/payout"))
    lines = {x["member"]: x for x in report["statements"]}

    # the leader plays M02's vote call on screen: PIN, then yes; the payout is approved
    turn = call(lead, {"flow": "statement", "member_id": f"{G}-M02", "order_id": oid, "ref_id": lines[f"{G}-M02"]["line"],
                       "day": DAY.isoformat()}, "1234", "1")
    assert turn["done"]
    assert ok(ob.get(f"/orders/{oid}/groups/{G}/payout"))["status"] == "approved"

    # the federation: release is refused until the buyer has paid; then paid, and M05's UPI fails
    release = f"/orders/{oid}/groups/{G}/payout/release"
    assert "buyer" in ok(ob.post(release, json={}), 409)["detail"]
    ok(ob.post(f"/orders/{oid}/buyer-payments", json={"amount": report["received"], "ref": "UTR-DEMO-1",
                                                      "day": DAY.isoformat()}))
    paid = {x["member"]: x for x in ok(ob.post(release, json={}))["statements"]}
    assert paid[f"{G}-M05"]["payment"]["status"] == "failed"

    # her leader proposes a new UPI ID; she confirms it on her call; the federation retries
    assert ok(lead.put(f"/members/{G}-M05/payout-account", json={"upi_id": "rekha.k@okaxis"}))["pending"]
    assert call(lead, {"flow": "account", "member_id": f"{G}-M05", "order_id": oid, "day": DAY.isoformat()},
                "1234", "1")["done"]
    retried = ok(ob.post(f"/payout-lines/{paid[f'{G}-M05']['line']}/retry", json={}))
    assert retried["payment"]["status"] == "processed"
    assert ok(ob.get(f"/orders/{oid}/groups/{G}/payout"))["status"] == "paid"


def test_the_making_buttons_for_each_role(oid):
    lead, ob = signin(LEAD1), signin(OB)
    g1 = "SIM-SHG-01"
    ok(lead.post(f"/orders/{oid}/checkins", json={"member_id": f"{g1}-M02", "day": DAY.isoformat(), "made": 12}))
    ok(lead.post(f"/orders/{oid}/absences", json={"member_id": f"{g1}-M03", "start": DAY.isoformat(), "days": 2,
                                                  "reason": "illness"}))
    ok(lead.post(f"/orders/{oid}/handovers", json={"member_id": f"{g1}-M02", "handed_in": 12, "passed": 12}))
    ok(lead.post(f"/orders/{oid}/groups/{g1}/alerts/seen", json={"day": DAY.isoformat(), "keys": []}))
    ok(lead.post(f"/members/{g1}-M04/pin", json={"pin": "4321"}))
    ok(ob.post(f"/orders/{oid}/groups/{g1}/receipt", json={"day": DAY.isoformat(), "sent": 12, "accepted": 12}), 200, 409)
    ok(ob.post(f"/orders/{oid}/buyer-update", json={"day": DAY.isoformat()}))
    ok(ob.get("/calls/schedule", params={"day": DAY.isoformat()}))
    # whole-order reads and moves stay with the federation
    assert lead.get(f"/orders/{oid}").status_code == 403
    assert lead.get(f"/orders/{oid}/progress", params={"today": DAY.isoformat()}).status_code == 403
    assert lead.post(f"/orders/{oid}/moves", json={"today": DAY.isoformat()}).status_code == 403
    ok(ob.get(f"/orders/{oid}"))
