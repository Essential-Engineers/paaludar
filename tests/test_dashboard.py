"""The leader and federation screens: the leader changing members' numbers, recording an absence
for a member, checking photos against the sample, and what the two views show (and never show)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar.api import public
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Event
from paaludar.seed import seed

DAY = date(2026, 11, 25)
G, OTHER = "SIM-SHG-01", "SIM-SHG-02"
LEADER = f"{G}-M01"
M = {i: f"{G}-M{i:02d}" for i in range(1, 11)}


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": DAY.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    client.post(f"/orders/{oid}/groups/{G}/split", json={"leader": LEADER, "today": DAY.isoformat()})
    client.oid = oid
    return client


def _numbers(c):
    return {a["member"]: a for a in c.get(f"/orders/{c.oid}").json()["assignments"] if a["member"].startswith(G)}


def test_leader_moves_pieces_between_members_before_they_are_asked(c):
    url = f"/orders/{c.oid}/groups/{G}/split/adjust"
    before = _numbers(c)
    a, b = before[M[2]]["proposed"], before[M[3]]["proposed"]
    assert c.post(url, json={"leader": M[2], "numbers": {M[2]: a - 5, M[3]: b + 5}}).status_code == 409
    r = c.post(url, json={"leader": LEADER, "numbers": {M[2]: a - 5, M[3]: b + 6}})
    assert r.status_code == 409 and "add up" in r.json()["detail"]
    r = c.post(url, json={"leader": LEADER, "numbers": {M[2]: a - 5, M[3]: b + 5}})
    assert r.status_code == 200 and isinstance(r.json()["over_capacity"], list)
    after = _numbers(c)
    assert after[M[2]]["proposed"] == a - 5 and after[M[3]]["proposed"] == b + 5

    c.post(f"/assignments/{after[M[2]]['id']}/respond", json={"accept": a - 5})
    r = c.post(url, json={"leader": LEADER, "numbers": {M[2]: a - 6, M[3]: b + 6}})
    assert r.status_code == 409 and "already answered" in r.json()["detail"]
    for x in _numbers(c).values():  # everyone else accepts
        if x["status"] == "proposed":
            c.post(f"/assignments/{x['id']}/respond", json={"accept": x["proposed"]})


def test_leader_records_an_absence_she_was_told_in_person(c):
    body = {"member_id": M[4], "start": DAY.isoformat(), "days": 2, "reason": "illness"}
    assert c.post(f"/orders/{c.oid}/absences", json=body | {"actor": f"{OTHER}-M01"}).status_code == 409
    assert c.post(f"/orders/{c.oid}/absences", json=body | {"actor": LEADER, "days": 40}).status_code == 422
    assert c.post(f"/orders/{c.oid}/absences", json=body | {"actor": LEADER}).status_code == 200
    with SessionLocal() as s:
        e = s.scalars(select(Event).where(Event.kind == "absence").order_by(Event.seq.desc())).first()
        assert e.payload["actor"] == LEADER and e.payload["member"] == M[4]
    view = c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": DAY.isoformat()}).json()
    m4 = next(m for m in view["members"] if m["id"] == M[4])
    assert m4["away"]["reason"] == "illness"


def test_views_show_progress_but_never_full_accounts(c):
    c.post(f"/orders/{c.oid}/checkins", json={"member_id": M[5], "day": DAY.isoformat(), "made": 18, "channel": "leader"})
    r = c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": DAY.isoformat()})
    view = r.json()
    assert view["group"]["leader_name"] and len(view["members"]) == 10
    m5 = next(m for m in view["members"] if m["id"] == M[5])
    assert m5["made_today"] == 18 and m5["account"]["to"] == "fa***@testupi"
    fed = c.get("/dashboard/federation", params={"order_id": c.oid, "day": DAY.isoformat()})
    assert fed.status_code == 200 and fed.json()["buyer"]["paid"] == 0
    assert any(g["id"] == G and g["made"] >= 18 for g in fed.json()["groups"])
    for text in (r.text, fed.text):
        assert "failure05@testupi" not in text and "910000000004" not in text and "pin_hash" not in text
        assert "770000010001" not in text
    assert c.get("/orders").json()[0]["id"] == c.oid


def test_the_page_is_never_on_the_public_app(c):
    assert c.get("/dashboard/").status_code in (200, 503)  # 503 until frontend/ is built
    pub = TestClient(public.app)
    for path in ("/dashboard", "/dashboard/", "/dashboard/assets/main.js", "/federations", f"/orders/{c.oid}/sample/photo", "/quality/1/photo"):
        assert pub.get(path).status_code == 404


def test_leader_sees_each_photo_beside_the_sample_and_decides(c):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    def view():
        return c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": DAY.isoformat()}).json()

    assert view()["order"]["has_sample"] is False and view()["photos"] == []
    assert c.get(f"/orders/{c.oid}/sample/photo").status_code == 404
    c.post(f"/orders/{c.oid}/sample", data={"actor": "SIM-CLF-01:office-bearer"}, files={"photo": ("s.png", png, "image/png")})
    fake = c.post(f"/orders/{c.oid}/photos", data={"member_id": M[6]}, files={"photo": ("p.png", b"just text", "image/png")})
    assert fake.status_code == 415 and view()["photos"] == []  # what is in the file counts, not its name
    qc = c.post(f"/orders/{c.oid}/photos", data={"member_id": M[6]}, files={"photo": ("p.png", png[:-1], "image/png")}).json()
    v = view()
    assert v["order"]["has_sample"] and v["photos_waiting"] == 1
    p = v["photos"][0]
    assert p["id"] == qc["id"] and p["member"] == M[6] and p["name"] and p["checker"] == "manual" and p["flags"]
    assert c.get(f"/orders/{c.oid}/sample/photo").content == png
    assert c.get(f"/quality/{qc['id']}/photo").content == png[:-1]
    assert c.get("/quality/999999/photo").status_code == 404
    c.post(f"/quality/{qc['id']}/decide", json={"leader": LEADER, "decision": "rework", "note": "print faded"})
    assert view()["photos"] == []


def test_a_new_order_opens_before_it_is_quoted(c):
    assert "SIM-CLF-01" in {f["id"] for f in c.get("/federations").json()}
    oid = c.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "file folder",
                                  "quantity": 500, "price_per_piece": rupees(30), "material_per_piece": rupees(9),
                                  "due": "2026-12-20"}).json()["id"]
    r = c.get("/dashboard/federation", params={"order_id": oid, "day": DAY.isoformat()})
    assert r.status_code == 200 and r.json()["groups"] == [] and r.json()["order"]["days_left"] is None
