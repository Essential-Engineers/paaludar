"""Week 1 flow against Postgres: intake -> costing -> group split -> approval -> member split -> acceptance."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import engine
from paaludar.seed import seed

TODAY = "2026-11-25"


@pytest.fixture(scope="module")
def client():
    seed()
    return TestClient(app)


def test_week1_flow(client):
    r = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Corporate Buyer", "product": "cloth bag",
        "spec": {"size_cm": [35, 40], "handle_cm": 60}, "quantity": 10_000,
        "price_per_piece": rupees(38), "material_per_piece": rupees(18),
        "overhead_total": rupees(20_000), "due": "2026-12-15",
    })
    order_id = r.json()["id"]

    q = client.post(f"/orders/{order_id}/quote", json={"daily_wage": rupees(400)}).json()
    assert q["cost_per_piece"] < q["floor_price_per_piece"]
    assert "say" in q

    split = client.post(f"/orders/{order_id}/split", json={"today": TODAY}).json()
    assert sum(split["shares"].values()) + split["reserve"] + split["unplaced"] == 10_000
    assert split["shares"]["SIM-SHG-04"] > 0  # new group gets work

    # member split is refused before the federation approves
    r = client.post(f"/orders/{order_id}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M01", "today": TODAY})
    assert r.status_code == 409
    client.post(f"/orders/{order_id}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})

    # only the leader may split
    r = client.post(f"/orders/{order_id}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M02", "today": TODAY})
    assert r.status_code == 409
    shares = client.post(f"/orders/{order_id}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M01", "today": TODAY}).json()
    assert len(shares) == 10

    order = client.get(f"/orders/{order_id}").json()
    first = order["assignments"][0]
    offers = client.post(f"/assignments/{first['id']}/respond", json={"accept": first["proposed"] - 20}).json()["offers"]
    assert sum(offers.values()) == 20
    order = client.get(f"/orders/{order_id}").json()
    receivers = [a for a in order["assignments"] if a["member"] in offers]
    assert all(a["status"] == "proposed" for a in receivers)

    # once members have answered, neither the cost nor the group's split can be run again
    r = client.post(f"/orders/{order_id}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M01", "today": TODAY})
    assert r.status_code == 409 and "answered" in r.json()["detail"]
    assert client.post(f"/orders/{order_id}/quote", json={"daily_wage": rupees(400)}).status_code == 409
    assert client.get(f"/orders/{order_id}").json()["status"] == "in_production"

    v = client.get("/ledger/verify").json()
    assert v["intact"] and v["entries"] >= 7


def test_events_cannot_be_edited(client):
    with pytest.raises(Exception, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("UPDATE events SET kind = 'x' WHERE seq = 0"))
