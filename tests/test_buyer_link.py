"""The buyer's private tracking link, as real signed-in people: who can make one, what it opens,
how it stops working, and what it never shows."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import LEAD1, OB, VIEWER, signin
from test_demo_journey import _demo_setup

from paaludar.api.main import app
from paaludar.buyer_view import VIEW_KEYS
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import BuyerLink, Event, Federation, Group, Member

G = "SIM-SHG-03"


@pytest.fixture(scope="module")
def oid(real_auth):
    return _demo_setup().build("voting", [G])  # in production, one group delivered and voting


def share(ob: TestClient, order_id: int) -> str:
    r = ob.post(f"/orders/{order_id}/buyer-links", json={})
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert path.startswith("/track#")
    return path.split("#", 1)[1]


def view(token: str):
    return TestClient(app).post("/track/view", json={"token": token})


def test_the_buyer_opens_their_order_with_only_the_agreed_fields(oid):
    ob = signin(OB)
    r = view(share(ob, oid))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    v = r.json()
    assert set(v) == VIEW_KEYS  # a new field must be added here on purpose, not slip through
    assert set(v["order"]) == {"buyer", "product", "quantity", "due", "price_per_piece", "made_by"}
    assert set(v["progress"]) == {"made", "delivered", "accepted", "outstanding", "forecast", "short"}
    assert v["receipts"] and set(v["receipts"][0]) == {"day", "sent", "accepted", "ref"}
    assert v["receipts"][0]["ref"] == "GRN-DEMO-1"
    assert set(v["payments"]) == {"for_accepted", "deducted", "kept", "paid", "balance", "owed_back", "received"}
    assert set(v["makers"]) == {"groups", "women", "paid_to_women_bp"}
    assert v["makers"]["groups"] >= 1 and v["makers"]["women"] >= v["makers"]["groups"]
    assert v["progress"]["accepted"] == v["receipts"][0]["accepted"]
    assert v["payments"]["for_accepted"] == v["progress"]["accepted"] * v["order"]["price_per_piece"]


def test_the_buyer_sees_no_one_by_name_and_none_of_the_federations_numbers(oid):
    text = view(share(signin(OB), oid)).text
    with SessionLocal() as s:
        fed = s.get(Federation, "SIM-CLF-01").name
        people = [m.name for m in s.scalars(select(Member))] + [m.id for m in s.scalars(select(Member))]
        places = [g.name for g in s.scalars(select(Group))] + [g.village for g in s.scalars(select(Group))]
    for x in people + places:
        if len(x) >= 4 and x not in fed:
            assert x not in text, x
    for x in ("SIM-SHG", "+91", "@", "wage", "margin", "floor", "reserve", "vote", "share", "labour", "fund", "material"):
        assert x not in text.lower(), x


def test_the_buyer_sees_their_own_payments(oid):
    ob = signin(OB)
    r = ob.post(f"/orders/{oid}/buyer-payments", json={"amount": rupees(50_000), "ref": "UTR-BUYER-1", "day": date.today().isoformat()})
    assert r.status_code == 200, r.text
    p = view(share(ob, oid)).json()["payments"]
    assert p["paid"] == rupees(50_000) and p["received"][0]["ref"] == "UTR-BUYER-1"
    assert p["balance"] == max(p["for_accepted"] - p["deducted"] - p["paid"], 0)


def test_a_link_opens_only_its_own_order_and_shows_little_before_production(oid):
    ob = signin(OB)
    other = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Another Buyer", "product": "tote bag",
                                     "quantity": 500, "price_per_piece": rupees(60), "material_per_piece": rupees(20),
                                     "due": (date.today() + timedelta(days=40)).isoformat()}).json()["id"]
    first, second = view(share(ob, oid)).json(), view(share(ob, other)).json()
    assert first["order"]["product"] == "cloth bag" and second["order"]["product"] == "tote bag"
    assert "Another Buyer" not in json.dumps(first)
    assert second["stage"] == "Order received"
    assert second["progress"] is None and second["payments"] is None and second["makers"] is None and second["receipts"] == []


def test_a_switched_off_expired_or_unknown_link_opens_nothing(oid):
    ob = signin(OB)
    token = share(ob, oid)
    link = ob.get(f"/orders/{oid}/buyer-links").json()[0]
    assert link["active"] and link["last_seen_at"] is None
    assert view(token).status_code == 200
    assert ob.get(f"/orders/{oid}/buyer-links").json()[0]["last_seen_at"] is not None
    assert ob.post(f"/orders/{oid + 1}/buyer-links/{link['id']}/revoke", json={}).status_code == 404  # wrong order
    assert ob.post(f"/orders/{oid}/buyer-links/{link['id']}/revoke", json={}).status_code == 200
    assert view(token).status_code == 404
    expiring = share(ob, oid)
    with SessionLocal.begin() as s:
        s.scalars(select(BuyerLink).order_by(BuyerLink.id.desc())).first().expires_at = datetime.now(UTC) - timedelta(minutes=1)
    assert view(expiring).status_code == 404
    for bad in ("", "x" * 43, token[:-1]):
        assert view(bad).status_code == 404


def test_only_office_bearers_make_or_list_links(oid):
    for who in (LEAD1, VIEWER):
        c = signin(who)
        assert c.post(f"/orders/{oid}/buyer-links", json={}).status_code == 403, who
        assert c.get(f"/orders/{oid}/buyer-links").status_code == 403, who
    assert TestClient(app).post(f"/orders/{oid}/buyer-links", json={}).status_code == 401


def test_the_token_is_never_stored_or_logged(oid):
    ob = signin(OB)
    token = share(ob, oid)
    assert token not in json.dumps(ob.get(f"/orders/{oid}/buyer-links").json(), default=str)
    with SessionLocal() as s:
        assert all(token not in json.dumps(e.payload) for e in s.scalars(select(Event)))
        assert all(x.token_hash != token for x in s.scalars(select(BuyerLink)))


def test_the_tracking_page_is_private_and_separate_from_the_dashboard():
    r = TestClient(app).get("/track")
    assert r.status_code == 200 and "/track/view" in r.text
    assert r.headers["cache-control"] == "no-store" and "noindex" in r.headers["x-robots-tag"]
    assert "/dashboard" not in r.text and "demo" not in r.text.lower()
