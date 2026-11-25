"""Week 2 against Postgres: phone acceptance, check-in calls, a member falls behind,
another reports absence, work is moved with consent, photo quality check."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.seed import seed

START = date(2026, 11, 25)
G = "SIM-SHG-01"
LEADER = f"{G}-M01"
SLOW, AWAY = f"{G}-M03", f"{G}-M05"


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    r = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 10_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    })
    oid = r.json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    client.post(f"/orders/{oid}/groups/{G}/split", json={"leader": LEADER, "today": START.isoformat()})
    client.oid = oid
    return client


def _assignments(c):
    return {a["member"]: a for a in c.get(f"/orders/{c.oid}").json()["assignments"]}


def test_accept_by_phone(c):
    a = _assignments(c)[LEADER]
    r = c.post("/calls", json={"flow": "accept", "member_id": LEADER, "order_id": c.oid,
                               "day": START.isoformat(), "ref_id": a["id"]}).json()
    assert str(a["proposed"]) in r["say"] and r["language"] == "kn"
    assert c.post(f"/calls/{r['call']}/input", json={"digits": "1"}).json()["done"]
    for m, other in _assignments(c).items():
        if other["status"] == "proposed":
            c.post(f"/assignments/{other['id']}/respond", json={"accept": other["proposed"]})
    assert all(x["status"] == "accepted" for x in _assignments(c).values())


def test_checkin_round_and_moves(c):
    total_before = sum(a["accepted"] for a in _assignments(c).values())
    for d in range(3):
        day = START + timedelta(days=d)
        for call in c.post(f"/orders/{c.oid}/checkins/call", json={"today": day.isoformat()}).json():
            if not call["member"].startswith(G):
                continue
            cid = call["call"]
            if call["member"] == AWAY and d == 2:
                for key in ["*", "10#", "1"]:  # away 10 days, illness
                    t = c.post(f"/calls/{cid}/input", json={"digits": key}).json()
                assert t["done"]
                continue
            n = 0 if call["member"] == SLOW else 20
            c.post(f"/calls/{cid}/input", json={"digits": f"{n}#"})
            assert c.post(f"/calls/{cid}/input", json={"digits": "1"}).json()["done"]

    today = START + timedelta(days=2)
    report = {r["member"]: r for r in c.get(f"/orders/{c.oid}/progress", params={"today": today.isoformat()}).json()}
    assert report[SLOW]["short"] > 0 and report[AWAY]["days_out"] == 10
    assert report[LEADER]["made"] == 60

    moves = c.post(f"/orders/{c.oid}/moves", json={"today": today.isoformat()}).json()
    givers = {m["from"] for m in moves}
    assert givers == {SLOW, AWAY}
    assert all(m["to"] not in givers for m in moves)

    # first offer accepted on a phone call, second declined, the rest left open
    first, second = moves[0], moves[1]
    before = _assignments(c)
    r = c.post("/calls", json={"flow": "offer", "member_id": first["to"], "order_id": c.oid,
                               "day": today.isoformat(), "ref_id": first["id"]}).json()
    assert str(first["pieces"]) in r["say"]
    c.post(f"/calls/{r['call']}/input", json={"digits": "1"})
    assert c.post(f"/transfers/{second['id']}/respond", json={"accept": False}).json()["status"] == "declined"

    after = _assignments(c)
    assert sum(a["accepted"] for a in after.values()) == total_before  # pieces moved, none lost
    assert after[first["to"]]["accepted"] == before[first["to"]]["accepted"] + first["pieces"]
    assert after[first["from"]]["accepted"] == before[first["from"]]["accepted"] - first["pieces"]

    # a newer proposal lapses unanswered old ones
    c.post(f"/orders/{c.oid}/moves", json={"today": today.isoformat()})
    assert c.post(f"/transfers/{moves[-1]['id']}/respond", json={"accept": True}).status_code == 409


def test_quality_check(c):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    r = c.post(f"/orders/{c.oid}/photos", data={"member_id": LEADER}, files={"photo": ("p.png", png, "image/png")})
    assert r.status_code == 409  # no sample yet
    c.post(f"/orders/{c.oid}/sample", data={"actor": "buyer"}, files={"photo": ("s.png", png, "image/png")})
    qc = c.post(f"/orders/{c.oid}/photos", data={"member_id": SLOW}, files={"photo": ("p.png", png, "image/png")}).json()
    assert qc["checker"] == "manual" and qc["decision"] == "pending"
    assert c.post(f"/quality/{qc['id']}/decide", json={"leader": SLOW, "decision": "pass"}).status_code == 409
    assert c.post(f"/quality/{qc['id']}/decide", json={"leader": LEADER, "decision": "rework",
                                                       "note": "handle stitched short"}).json()["decision"] == "rework"
    assert c.get("/ledger/verify").json()["intact"]
