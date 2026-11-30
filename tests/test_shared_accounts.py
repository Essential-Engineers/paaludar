"""X-10: one account behind two members holds payment to it until the federation clears it, so a
leader can't route several shares to one account. Against Postgres with the simulated payer."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import disbursements, payouts
from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.core.payout import Vote
from paaludar.db import SessionLocal
from paaludar.models import Event, Member, Order, Payout
from paaludar.seed import seed

START = date(2026, 11, 25)
G = "SIM-SHG-01"
M = {i: f"{G}-M{i:02d}" for i in range(1, 11)}
LEADER, FED = M[1], "SIM-CLF-01:office-bearer"


def _blank(member_id):
    """As if she never gave an account, so her leader's first one takes effect at once (D3)."""
    with SessionLocal.begin() as s:
        m = s.get(Member, member_id)
        m.upi_id = m.bank_account = m.bank_ifsc = None


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": FED})
    client.post(f"/orders/{oid}/groups/{G}/split", json={"leader": LEADER, "today": START.isoformat()})
    accepted = {}
    for a in client.get(f"/orders/{oid}").json()["assignments"]:
        if a["member"].startswith(G):
            client.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
            accepted[a["member"]] = a["proposed"]
    for m, n in accepted.items():
        client.post(f"/orders/{oid}/handovers", json={"member_id": m, "handed_in": n, "passed": n, "leader": LEADER})
    sent = sum(accepted.values())
    client.post(f"/orders/{oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": sent, "accepted": sent, "actor": FED})
    client.post(f"/orders/{oid}/groups/{G}/close", json={"actor": FED})
    client.oid = oid
    return client


def test_a_leader_giving_one_account_to_two_members_is_flagged(c):
    _blank(M[3])
    r = c.put(f"/members/{M[3]}/payout-account", json={"actor": LEADER, "upi_id": " SIM02@TestUPI"})  # M02's, recased
    assert r.status_code == 200 and not r.json()["pending"]
    _blank(M[6])  # M04 is paid to a bank account; the same number under another branch's IFSC
    c.put(f"/members/{M[6]}/payout-account", json={"actor": LEADER, "bank_account": "910000000004", "ifsc": "SIMB0000999"})
    with SessionLocal() as s:
        flagged = {e.payload["member"]: e.payload["with"] for e in
                   s.scalars(select(Event).where(Event.kind == "account.shared_flagged"))}
    assert flagged == {M[3]: [M[2]], M[6]: [M[4]]}
    v = c.get("/dashboard/leader", params={"order_id": c.oid, "group_id": G, "day": "2026-12-14"}).json()
    acc = {m["id"]: m["account"] for m in v["members"]}
    assert acc[M[2]]["shared_with"] == ["Geetha"] and not acc[M[2]]["shared_allowed"]
    assert acc[M[4]]["shared_with"] and acc[M[7]]["shared_with"] == []
    fed = c.get("/dashboard/federation", params={"order_id": c.oid, "day": "2026-12-14"}).json()
    g = next(x for x in fed["groups"] if x["id"] == G)
    assert {x["member"] for x in g["shared_accounts"]} == {M[2], M[3], M[4], M[6]}


def test_payment_to_a_shared_account_is_held_until_the_federation_clears_it(c):
    with SessionLocal() as s:
        o = s.get(Order, c.oid)
        payouts.prepare_payout(s, o, G, 1000, LEADER)
        p = payouts.open_vote(s, o, G, LEADER)
        for line in p.lines:
            if p.status != "voting":
                break  # a majority approved
            payouts.mark_heard(s, line, via="test")
            payouts.record_vote(s, line, Vote.APPROVE, via="test")
        received = p.received
        s.commit()
    c.post(f"/orders/{c.oid}/buyer-payments", json={"actor": FED, "amount": received, "ref": "UTR1"})
    report = c.post(f"/orders/{c.oid}/groups/{G}/payout/release", json={"actor": FED}).json()
    pay = {x["member"]: x["payment"] for x in report["statements"]}
    for m in (M[2], M[3], M[4], M[6]):
        assert pay[m]["status"] == "failed" and "held until the federation checks it" in pay[m]["reason"]
    assert pay[M[7]]["status"] == "processed"
    lines = {x["member"]: x for x in report["statements"]}
    assert lines[M[3]]["shared_with"] == ["Savitha"]

    retry = f"/payout-lines/{lines[M[3]]['line']}/retry"
    r = c.post(retry, json={"actor": FED})
    assert r.status_code == 409 and "same account as Savitha" in r.json()["detail"]  # no pile of failed attempts

    allow = f"/members/{M[2]}/shared-account/allow"
    assert c.post(allow, json={"actor": LEADER, "note": "household"}).status_code == 409
    assert c.post(allow, json={"actor": FED, "note": " "}).status_code == 409
    assert c.post(allow, json={"actor": FED, "note": "mother and daughter, one household account"}).json() == {
        "members": [M[2], M[3]], "to": "si***@testupi"}
    assert c.post(retry, json={"actor": FED}).json()["payment"]["status"] == "processed"
    assert c.post(f"/payout-lines/{lines[M[2]]['line']}/retry", json={"actor": FED}).json()["payment"]["status"] == "processed"
    assert c.post(f"/payout-lines/{lines[M[6]]['line']}/retry", json={"actor": FED}).status_code == 409  # not cleared


def test_clearing_lapses_when_someone_else_joins_the_account(c):
    _blank(M[7])
    c.put(f"/members/{M[7]}/payout-account", json={"actor": LEADER, "upi_id": "sim02@testupi"})
    with SessionLocal() as s:
        why = disbursements.held(s, s.get(Member, M[2]))
        assert why and M[3] in why and M[7] in why


def test_accounts_stay_masked(c):
    with SessionLocal() as s:
        payloads = str([e.payload for e in s.scalars(select(Event).where(
            Event.kind.in_(("account.shared_flagged", "account.shared_allowed", "payout.transfer",
                            "member.payout_account"))))])
        assert s.scalars(select(Payout)).first() is not None
    assert "910000000004" not in payloads and "sim02@" not in payloads.lower()
    v = str(c.get("/dashboard/federation", params={"order_id": c.oid, "day": "2026-12-14"}).json())
    assert "910000000004" not in v and "sim02@" not in v.lower()
