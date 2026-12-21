"""Sign-in, roles and scope, through the real checks (no trusted test principal): who may do what,
and only in their own federation or group. The actor in the event log is who signed in."""

from datetime import date

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar.api.access import POLICY
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal, settings
from paaludar.models import Event, Federation
from paaludar.seed import DEMO_PASSWORD, seed

DAY = date(2026, 11, 25)
ADMIN, OB, VIEWER = "+919900000001", "+919900000002", "+919900000003"
LEAD1, LEAD3 = "+919000000001", "+919000000021"  # leaders of SIM-SHG-01 and SIM-SHG-03


def signin(phone: str, pw: str = DEMO_PASSWORD) -> TestClient:
    c = TestClient(app)
    r = c.post("/auth/login", json={"phone": phone, "password": pw})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    return c


@pytest.fixture(scope="module")
def oid(real_auth):
    seed()
    with SessionLocal.begin() as s:
        s.add(Federation(id="SIM-CLF-02", name="Another federation (simulated)"))
    ob = signin(OB)
    r = ob.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15"})
    assert r.status_code == 200, r.text
    order = r.json()["id"]
    assert ob.post(f"/orders/{order}/quote", json={"daily_wage": rupees(400)}).status_code == 200
    assert ob.post(f"/orders/{order}/split", json={"today": DAY.isoformat()}).status_code == 200
    assert ob.post(f"/orders/{order}/split/approve", json={}).status_code == 200
    return order


def _endpoints(routes) -> list[str]:
    out = []
    for r in routes:
        if isinstance(r, APIRoute | APIWebSocketRoute):
            out.append(r.endpoint.__name__)
        elif (inner := getattr(r, "original_router", None) or getattr(r, "router", None)) is not None:
            out += _endpoints(inner.routes)  # an included router
    return out


def test_every_route_has_an_access_rule():
    names = _endpoints(app.routes)
    assert len(names) == len(set(names)), "endpoint names must be unique: POLICY is keyed by them"
    assert sorted(set(names) - POLICY.keys()) == []
    assert sorted(POLICY.keys() - set(names)) == []


def test_nothing_without_signing_in_but_the_page_and_health(oid):
    c = TestClient(app)
    assert c.get("/dashboard/").status_code in (200, 503)  # served without sign-in, whether built or not
    assert c.get("/healthz").status_code == 200
    for path in ("/orders", f"/orders/{oid}", "/groups", "/auth/me", "/ledger/verify"):
        assert c.get(path).status_code == 401, path
    assert c.post(f"/orders/{oid}/groups/SIM-SHG-01/payout/release", json={}).status_code == 401


def test_wrong_password_then_locked_after_five_tries(oid):
    admin = signin(ADMIN)
    r = admin.post("/users", json={"name": "Lock test", "role": "viewer", "phone": "98450 00099",
                                   "federation_id": "SIM-CLF-01", "password": "first-pass-1"})
    assert r.status_code == 200, r.text
    c = TestClient(app)
    assert c.post("/auth/login", json={"phone": "+919845000099", "password": "nope"}).status_code == 401
    assert c.post("/auth/login", json={"phone": "+910000000000", "password": "nope"}).status_code == 401
    for _ in range(4):
        c.post("/auth/login", json={"phone": "9845000099", "password": "nope"})
    locked = c.post("/auth/login", json={"phone": "9845000099", "password": "first-pass-1"})
    assert locked.status_code == 429
    admin.post(f"/users/{r.json()['id']}/password", json={"password": "second-pass-2"})  # also unlocks
    assert c.post("/auth/login", json={"phone": "9845000099", "password": "second-pass-2"}).status_code == 200


def test_a_reset_password_must_be_changed_before_anything_else(oid):
    admin = signin(ADMIN)
    admin.post("/users", json={"name": "New bearer", "role": "office_bearer", "phone": "9845000088",
                               "federation_id": "SIM-CLF-01", "password": "temporary-1"})
    c = signin("9845000088", "temporary-1")
    assert c.get("/auth/me").json()["user"]["must_change_password"] is True
    assert c.get("/orders").status_code == 403
    r = c.post("/auth/password", json={"current": "temporary-1", "new": "my-own-pass-9"})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    assert c.get("/orders").status_code == 200


def test_a_change_needs_the_csrf_token(oid):
    ob = signin(OB)
    token = ob.headers.pop("X-CSRF-Token")
    assert ob.post(f"/orders/{oid}/buyer-update", json={"day": DAY.isoformat()}).status_code == 403
    ob.headers["X-CSRF-Token"] = token
    assert ob.post(f"/orders/{oid}/buyer-update", json={"day": DAY.isoformat()}).status_code not in (401, 403)


def test_the_log_names_who_signed_in_not_who_the_request_claims(oid):
    ob = signin(OB)
    me = ob.get("/auth/me").json()["user"]
    with SessionLocal() as s:
        approved = s.scalars(select(Event).where(Event.kind == "order.split_approved")).all()[-1]
    assert approved.payload["actor"] == f"SIM-CLF-01:office-bearer:u{me['id']}"
    lead = signin(LEAD1)
    r = lead.post(f"/orders/{oid}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-03-M01", "today": DAY.isoformat()})
    assert r.status_code == 200, r.text
    with SessionLocal() as s:
        split = s.scalars(select(Event).where(Event.kind == "group.split_proposed")).all()
    assert split and split[-1].payload["actor"] == "SIM-SHG-01-M01"


def test_a_leader_sees_and_acts_only_for_her_own_group(oid):
    lead = signin(LEAD1)
    assert lead.get("/dashboard/leader", params={"order_id": oid, "group_id": "SIM-SHG-01",
                                                 "day": DAY.isoformat()}).status_code == 200
    assert lead.get("/dashboard/leader", params={"order_id": oid, "group_id": "SIM-SHG-03",
                                                 "day": DAY.isoformat()}).status_code == 403
    assert [g["id"] for g in lead.get("/groups").json()] == ["SIM-SHG-01"]
    assert lead.post(f"/orders/{oid}/checkins", json={"member_id": "SIM-SHG-03-M02", "day": DAY.isoformat(),
                                                      "made": 5}).status_code == 403
    assert lead.post(f"/orders/{oid}/groups/SIM-SHG-03/split", json={"today": DAY.isoformat()}).status_code == 403
    assert lead.put("/members/SIM-SHG-03-M05/payout-account", json={"upi_id": "x@okaxis"}).status_code == 403
    assert lead.get("/dashboard/federation", params={"order_id": oid, "day": DAY.isoformat()}).status_code == 403
    assert lead.post(f"/orders/{oid}/groups/SIM-SHG-01/payout/release", json={}).status_code == 403
    other = signin(LEAD3)
    assert other.get("/dashboard/leader", params={"order_id": oid, "group_id": "SIM-SHG-01",
                                                  "day": DAY.isoformat()}).status_code == 403


def test_roles_the_viewer_reads_and_changes_nothing(oid):
    v = signin(VIEWER)
    assert v.get("/dashboard/federation", params={"order_id": oid, "day": DAY.isoformat()}).status_code == 200
    assert v.get("/ledger/verify").json()["intact"] is True
    assert v.post(f"/orders/{oid}/buyer-payments", json={"amount": 100, "ref": "UTR1"}).status_code == 403
    assert v.post("/users", json={"name": "x", "role": "viewer", "phone": "9845000077",
                                  "password": "whatever-1"}).status_code == 403


def test_another_federation_sees_none_of_this_one(oid):
    admin = signin(ADMIN)
    r = admin.post("/users", json={"name": "Bearer two", "role": "office_bearer", "phone": "9845000066",
                                   "federation_id": "SIM-CLF-02", "password": "temporary-2"})
    assert r.status_code == 200, r.text
    c = signin("9845000066", "temporary-2")
    r = c.post("/auth/password", json={"current": "temporary-2", "new": "bearer-two-pass"})
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    assert c.get("/orders").json() == []
    assert c.get(f"/orders/{oid}").status_code == 403
    assert c.get("/groups").json() == []
    assert c.post(f"/orders/{oid}/buyer-payments", json={"amount": 100, "ref": "UTR2"}).status_code == 403
    assert c.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "b", "product": "p", "quantity": 1,
                                   "price_per_piece": 1, "material_per_piece": 1, "due": "2026-12-31"}).status_code == 403
    assert [u["federation"]["id"] for u in c.get("/users").json()] == ["SIM-CLF-02"]
    ob = signin(OB)
    assert ob.post(f"/users/{r.json()['user']['id']}/active", json={"active": False}).status_code == 403


def test_office_bearer_adds_a_leader_account_for_her_federation_only(oid):
    ob = signin(OB)
    r = ob.post("/users", json={"name": "Leader two", "role": "leader", "member_id": "SIM-SHG-02-M01",
                                "password": "leader-two-1"})
    assert r.status_code == 409  # seeded already; one account per leader
    r = ob.post("/users", json={"name": "Not a leader", "role": "leader", "member_id": "SIM-SHG-02-M05",
                                "password": "leader-two-1"})
    assert r.status_code == 400
    r = ob.post("/users", json={"name": "Admin?", "role": "admin", "phone": "9845000055", "password": "admin-pass-1"})
    assert r.status_code == 403


def test_demo_routes_exist_only_in_demo_mode(oid, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", False)  # whatever the local .env says
    lead = signin(LEAD1)
    body = {"flow": "checkin", "member_id": "SIM-SHG-01-M02", "order_id": oid, "day": DAY.isoformat()}
    assert lead.post("/calls", json=body).status_code == 404
    assert TestClient(app).get("/auth/demo-users").status_code == 404
    monkeypatch.setattr(settings, "paaludar_demo", True)
    assert lead.post("/calls", json=body | {"member_id": "SIM-SHG-03-M02"}).status_code == 403
    users = TestClient(app).get("/auth/demo-users").json()
    assert {u["role"] for u in users} >= {"admin", "office_bearer", "leader", "viewer"}
    c = TestClient(app)
    r = c.post("/auth/demo-login", json={"user_id": users[0]["id"]})
    assert r.status_code == 200 and c.get("/auth/me").status_code == 200


def test_sign_out_ends_the_session(oid):
    c = signin(VIEWER)
    assert c.post("/auth/logout").status_code == 200
    assert c.get("/auth/me").status_code == 401
