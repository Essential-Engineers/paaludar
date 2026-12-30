"""Week 3, delivery, against Postgres: handovers to the leader, the buyer's receipt, closing each
group, and what that does to rates, reliability and the order's status."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Call, Disbursement, Event, Group, Member, Payout
from paaludar.seed import seed

START = date(2026, 11, 25)
GROUPS = ["SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04"]
G = GROUPS[0]
LEADER, M02, M03, M05 = (f"{G}-M0{i}" for i in (1, 2, 3, 5))
FED = "SIM-CLF-01:office-bearer"


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 10_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    client.post(f"/orders/{oid}/split", json={"today": START.isoformat()})
    client.post(f"/orders/{oid}/split/approve", json={"approver": FED})
    for g in GROUPS:
        client.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": START.isoformat()})
    for a in client.get(f"/orders/{oid}").json()["assignments"]:
        client.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    for d in range(3):  # M03 reports three working days
        client.post(f"/orders/{oid}/checkins", json={"member_id": M03, "day": (START + timedelta(days=d)).isoformat(), "made": 20})
    client.oid = oid
    return client


def _order(c):
    return c.get(f"/orders/{c.oid}").json()


def _committed(c, group):
    return {a["member"]: a["accepted"] for a in _order(c)["assignments"] if a["member"].startswith(group)}


def _rates(member_id):
    with SessionLocal() as s:
        m = s.get(Member, member_id)
        return m.measured_rate, m.reliability_bp


def test_only_the_leader_records_handovers(c):
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 10, "leader": M03})
    assert r.status_code == 409 and "leader" in r.json()["detail"]
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 11, "leader": LEADER})
    assert r.status_code == 409


def test_receipt_needs_every_handover(c):
    c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 10, "passed": 10, "leader": LEADER})
    r = c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={"day": "2026-12-14", "sent": 10, "accepted": 10, "actor": FED})
    assert r.status_code == 409 and "handover not recorded" in r.json()["detail"]


def test_receipt_then_correction_then_close(c):
    committed = _committed(c, G)
    share = next(x["proposed"] for x in _order(c)["shares"] if x["group"] == G)
    for m, n in committed.items():
        handed = n - 30 if m == M05 else n  # M05 fell short without reporting an absence
        passed = handed - 4 if m == M03 else handed  # the leader sent 4 of M03's back for rework
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": handed, "passed": passed, "leader": LEADER})
    passed_total = sum(committed.values()) - 30 - 4
    sent = min(passed_total, share)
    r = c.post(f"/orders/{c.oid}/groups/{G}/receipt", json={
        "day": "2026-12-14", "sent": sent, "accepted": sent - 12, "tagged": {M02: 5}, "buyer_ref": "GRN-0042", "actor": FED})
    assert r.status_code == 200, r.text
    rows = {x["member"]: x for x in r.json()["members"]}
    assert sum(x["paid"] for x in rows.values()) == sent - 12
    assert rows[M03]["checked_in"] == 60 and rows[M03]["passed"] == committed[M03] - 4

    # a re-count before closing re-works the paid pieces
    before = rows[M02]["paid"]
    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": committed[M02],
                                                   "passed": committed[M02] - 2, "leader": LEADER})
    assert r.status_code == 200 and r.json()["paid"] <= before

    rate_before, rel_before = _rates(M03)
    r = c.post(f"/orders/{c.oid}/groups/{G}/close", json={"actor": FED})
    assert r.status_code == 200 and r.json()["order_status"] == "in_production"  # other groups still out
    upd = {u["member_id"]: u for u in r.json()["members"]}
    assert upd[M03]["observed_rate"] == round(committed[M03] / 3)  # finished in her 3 reported days
    assert _rates(M03)[0] == upd[M03]["rate"] != rate_before
    assert upd[M05]["order_reliability_bp"] < 10_000

    r = c.post(f"/orders/{c.oid}/handovers", json={"member_id": M02, "handed_in": 1, "passed": 1, "leader": LEADER})
    assert r.status_code == 409 and "closed" in r.json()["detail"]
    with SessionLocal() as s:
        assert s.get(Group, G).delivered_orders == 7  # seeded with 6


def test_absence_is_excused(c):
    c2 = c.post("/calls", json={"flow": "checkin", "member_id": f"{GROUPS[1]}-M02", "order_id": c.oid,
                                "day": START.isoformat()}).json()["call"]
    for keys in ("*", "7#", "1"):
        c.post(f"/calls/{c2}/input", json={"digits": keys})
    g = GROUPS[1]
    for m, n in _committed(c, g).items():
        c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": n - 20 if m == f"{g}-M02" else n,
                                                   "passed": n - 20 if m == f"{g}-M02" else n, "leader": f"{g}-M01"})
    report = c.get(f"/orders/{c.oid}/groups/{g}/delivery").json()
    sent = min(sum(x["passed"] for x in report["members"]),
               next(x["proposed"] for x in _order(c)["shares"] if x["group"] == g))
    c.post(f"/orders/{c.oid}/groups/{g}/receipt", json={"day": "2026-12-14", "sent": sent, "accepted": sent, "actor": FED})
    upd = {u["member_id"]: u for u in c.post(f"/orders/{c.oid}/groups/{g}/close", json={"actor": FED}).json()["members"]}
    assert upd[f"{g}-M02"]["excused"] == 20 and upd[f"{g}-M02"]["order_reliability_bp"] == 10_000


def test_closed_groups_with_a_shortfall_are_partial(c):
    for g in GROUPS[2:]:
        for m, n in _committed(c, g).items():
            c.post(f"/orders/{c.oid}/handovers", json={"member_id": m, "handed_in": n, "passed": n, "leader": f"{g}-M01"})
        share = next(x["proposed"] for x in _order(c)["shares"] if x["group"] == g)
        c.post(f"/orders/{c.oid}/groups/{g}/receipt", json={"day": "2026-12-14", "sent": share, "accepted": share, "actor": FED})
        r = c.post(f"/orders/{c.oid}/groups/{g}/close", json={"actor": FED})
    assert r.json()["order_status"] == "partial"
    assert c.get("/ledger/verify").json()["intact"]


def test_payout_statements_from_closed_delivery(c):
    r = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": M02})
    assert r.status_code == 409 and "leader" in r.json()["detail"]
    r = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 1000})
    assert r.status_code == 200, r.text
    p = r.json()
    report = c.get(f"/orders/{c.oid}/groups/{G}/delivery").json()
    accepted, handed = report["receipt"]["accepted"], sum(x["handed_in"] for x in report["members"])
    assert p["received"] == accepted * rupees(48) and p["material"] == handed * rupees(18)
    after_costs = p["received"] - p["material"] - p["overhead"]
    assert p["group_fund"] == round(after_costs / 10) and p["labour_pool"] == after_costs - p["group_fund"]
    st = {x["member"]: x for x in p["statements"]}
    assert sum(x["share"] for x in st.values()) == p["labour_pool"]
    assert st[M03]["not_paid"] >= 4  # the 4 the leader sent back, plus her part of untagged rejects
    per_piece = {x["share"] * 1000 // x["paid_pieces"] for x in st.values() if x["paid_pieces"]}
    assert max(per_piece) - min(per_piece) <= 1000 // min(x["paid_pieces"] for x in st.values() if x["paid_pieces"])

    smaller_fund = c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER, "fund_bp": 500}).json()
    assert smaller_fund["labour_pool"] > p["labour_pool"] and len(smaller_fund["statements"]) == len(st)
    assert c.get(f"/orders/{c.oid}/groups/{GROUPS[1]}/payout").status_code == 404
    assert c.get("/ledger/verify").json()["intact"]


def _statement_call(c, member, line):
    r = c.post("/calls", json={"flow": "statement", "member_id": member, "order_id": c.oid,
                               "day": "2026-12-16", "ref_id": line})
    return r


def _lines(c):
    p = c.get(f"/orders/{c.oid}/groups/{G}/payout").json()
    return p, {x["member"]: x for x in p["statements"]}


def test_statement_calls_and_vote(c):
    _, lines = _lines(c)
    assert _statement_call(c, M02, lines[M02]["line"]).status_code == 409  # voting not open yet
    assert c.post(f"/orders/{c.oid}/groups/{G}/payout/vote", json={"leader": M02}).status_code == 409
    assert c.post(f"/orders/{c.oid}/groups/{G}/payout/vote", json={"leader": LEADER}).json()["status"] == "voting"
    assert c.post(f"/orders/{c.oid}/groups/{G}/payout", json={"leader": LEADER}).status_code == 409  # frozen

    # M02: wrong PIN, then right; hears her statement; disputes
    call = _statement_call(c, M02, lines[M02]["line"]).json()
    assert "ಪಿನ್" in call["say"]
    assert "ಸರಿ ಇಲ್ಲ" in c.post(f"/calls/{call['call']}/input", json={"digits": "0000#"}).json()["say"]
    t = c.post(f"/calls/{call['call']}/input", json={"digits": "1234"}).json()
    assert f"{lines[M02]['share'] // 100} ರೂಪಾಯಿ" in t["say"]
    assert c.post(f"/calls/{call['call']}/input", json={"speech": "ಇಲ್ಲ"}).json()["done"]
    with SessionLocal() as s:
        assert s.get(Member, M02).pin_failures == 0  # reset by the right PIN

    # everyone else approves: still blocked by her dispute
    for m, x in lines.items():
        if m == M02:
            continue
        call = _statement_call(c, m, x["line"]).json()["call"]
        c.post(f"/calls/{call}/input", json={"digits": "1234"})
        c.post(f"/calls/{call}/input", json={"digits": "1"})
    p, _ = _lines(c)
    assert p["status"] == "voting" and p["vote"]["approvals"] == 9 and p["vote"]["disputes"] == [M02]

    # her leader talks to her; the numbers stand; resolving the dispute settles the vote
    assert c.post(f"/payout-lines/{lines[M02]['line']}/resolve", json={"leader": M03, "note": "x"}).status_code == 409
    c.post(f"/payout-lines/{lines[M02]['line']}/resolve", json={"leader": LEADER, "note": "recounted with her, 4 tagged rejects are hers"})
    p, _ = _lines(c)
    assert p["status"] == "approved" and p["vote"]["passes"]
    assert c.get("/ledger/verify").json()["intact"]


def test_release_pays_each_member_once_and_retries_a_failed_one(c):
    p, lines = _lines(c)
    assert p["status"] == "approved"
    release, retry = f"/orders/{c.oid}/groups/{G}/payout/release", f"/payout-lines/{lines[M05]['line']}/retry"
    assert c.post(release, json={"actor": LEADER}).status_code == 409  # the federation holds the money
    r = c.post(release, json={"actor": FED})
    assert r.status_code == 409 and "short" in r.json()["detail"]  # the buyer has not paid

    pays = f"/orders/{c.oid}/buyer-payments"
    assert c.post(pays, json={"actor": LEADER, "amount": p["received"], "ref": "UTR1"}).status_code == 409
    assert c.post(pays, json={"actor": FED, "amount": p["received"] - 100, "ref": "UTR1"}).status_code == 200
    assert c.post(pays, json={"actor": FED, "amount": 100, "ref": "UTR1"}).status_code == 409  # one payment, recorded twice
    r = c.post(release, json={"actor": FED})
    assert r.status_code == 409 and "Rs 1 short" in r.json()["detail"]
    assert c.post(pays, json={"actor": FED, "amount": 100, "ref": "UTR2"}).json()["paid_total"] == p["received"]

    report = c.post(release, json={"actor": FED}).json()
    pay = {x["member"]: x["payment"] for x in report["statements"]}
    assert pay[M05]["status"] == "failed" and pay[M05]["reason"]  # her UPI ID is a failing one (seed)
    assert pay[f"{G}-M04"]["method"] == "bank" and pay[f"{G}-M04"]["to"] == "XXXX0004 SIMB0000001"
    assert all(v["status"] == "processed" for m, v in pay.items() if m != M05)
    assert {k: report["group_fund_payment"][k] for k in ("status", "method", "to", "attempt", "reason")} == {
                                            "status": "processed", "method": "bank", "to": "XXXX0001 SIMB0000001",
                                            "attempt": 1, "reason": None}
    assert c.post(release, json={"actor": FED}).json()["status"] == "approved"  # not paid until everyone is
    with SessionLocal() as s:
        assert len(s.scalars(select(Disbursement)).all()) == len(lines) + 1  # the second release paid nobody

    account = f"/members/{M05}/payout-account"
    assert c.put(account, json={"actor": M03, "upi_id": "rekha.k@okaxis"}).status_code == 409
    assert c.put(account, json={"actor": LEADER, "bank_account": "12", "ifsc": "SBIN0008752"}).status_code == 409
    r = c.put(account, json={"actor": LEADER, "upi_id": "rekha.k@okaxis"}).json()
    assert r["pending"] and r["to"] == "re***@okaxis"  # her leader replacing it only proposes it
    again = c.post(retry, json={"actor": FED}).json()["payment"]
    assert again["status"] == "failed" and again["to"] == "fa***@testupi"  # never to an unconfirmed account

    call = c.post("/calls", json={"flow": "account", "member_id": M05, "order_id": c.oid, "day": "2026-12-17"}).json()
    assert "ಪಿನ್" in call["say"]
    t = c.post(f"/calls/{call['call']}/input", json={"digits": "1234"}).json()
    assert "r e" in t["say"] and "okaxis" in t["say"] and "rekha" not in t["say"]
    assert c.post(f"/calls/{call['call']}/input", json={"speech": "ಹೌದು"}).json()["done"]
    paid = c.post(retry, json={"actor": FED}).json()["payment"]
    assert paid["status"] == "processed" and paid["attempt"] == 3 and paid["to"] == "re***@okaxis"
    assert _lines(c)[0]["status"] == "paid"
    assert c.post(release, json={"actor": FED}).status_code == 409

    with SessionLocal() as s:
        payloads = str([e.payload for e in s.scalars(select(Event).where(Event.kind.like("%payout%")))])
        states = str([x.state for x in s.scalars(select(Call).where(Call.flow == "account"))])
    assert "910000000004" not in payloads and "rekha.k@" not in payloads and "770000010001" not in payloads
    assert "rekha" not in states  # the stored call holds only what she heard
    assert c.get("/ledger/verify").json()["intact"]


def test_member_refuses_an_account_change_on_her_call(c):
    member = f"{G}-M06"
    assert c.put(f"/members/{member}/payout-account", json={"actor": LEADER, "bank_account": "123456789012",
                                                             "ifsc": "SBIN0008752"}).json()["pending"]
    call = c.post("/calls", json={"flow": "account", "member_id": member, "order_id": c.oid}).json()["call"]
    assert "1 2" in c.post(f"/calls/{call}/input", json={"digits": "1234"}).json()["say"]  # ending in 9 0 1 2
    assert c.post(f"/calls/{call}/input", json={"digits": "2"}).json()["done"]
    with SessionLocal() as s:
        m = s.get(Member, member)
        assert m.upi_id and m.bank_account is None and m.pending_bank_account is None
        assert s.scalars(select(Event).where(Event.kind == "member.payout_account_refused")).first()
    assert c.post("/calls", json={"flow": "account", "member_id": member, "order_id": c.oid}).status_code == 409
    me = c.put(f"/members/{member}/payout-account", json={"actor": member, "upi_id": "x1@okaxis"}).json()
    assert me["pending"]  # anyone can claim to be her over the API; only her PIN on a call proves it


def test_whoever_set_her_pin_cannot_also_change_her_account(c):
    member, account = f"{G}-M07", f"/members/{G}-M07/payout-account"
    assert c.put(account, json={"actor": LEADER, "upi_id": "leader1@okaxis"}).json()["pending"]
    assert c.post(f"/members/{member}/pin", json={"pin": "4321", "actor": LEADER}).status_code == 200
    with SessionLocal() as s:
        assert s.get(Member, member).pending_upi_id is None  # her leader's proposal is dropped
    r = c.put(account, json={"actor": LEADER, "upi_id": "leader1@okaxis"})
    assert r.status_code == 409 and "PIN" in r.json()["detail"]
    assert c.post(f"/members/{member}/pin", json={"pin": "1234", "actor": FED}).status_code == 200
    assert c.put(account, json={"actor": LEADER, "upi_id": "leader1@okaxis"}).json()["pending"]


def test_pin_locks_after_repeated_failures_and_leader_resets(c):
    g = GROUPS[1]
    leader = f"{g}-M01"
    c.post(f"/orders/{c.oid}/groups/{g}/payout", json={"leader": leader})
    p = c.post(f"/orders/{c.oid}/groups/{g}/payout/vote", json={"leader": leader}).json()
    member, line = next((x["member"], x["line"]) for x in p["statements"] if x["member"] != leader)
    ended = 0
    for _ in range(2):  # 3 + 2 wrong PINs over two calls
        call = _statement_call(c, member, line).json()["call"]
        for _ in range(3):
            t = c.post(f"/calls/{call}/input", json={"digits": "9999"}).json()
            if t["done"]:
                ended += 1
                break
    assert ended == 2
    r = _statement_call(c, member, line)
    assert r.status_code == 409 and "locked" in r.json()["detail"]
    assert c.post(f"/members/{member}/pin", json={"pin": "5678", "actor": f"{GROUPS[0]}-M01"}).status_code == 409
    assert c.post(f"/members/{member}/pin", json={"pin": "5678", "actor": leader}).status_code == 200
    call = _statement_call(c, member, line).json()["call"]
    assert not c.post(f"/calls/{call}/input", json={"digits": "5678"}).json()["done"]
    with SessionLocal() as s:
        payloads = [e.payload for e in s.scalars(select(Event).where(Event.kind.like("pin.%")))]
    assert payloads and not any("5678" in str(x) or "9999" in str(x) for x in payloads)


def test_a_second_group_waits_for_the_buyer_money_that_covers_it(c):
    g = GROUPS[1]
    with SessionLocal.begin() as s:  # stands in for its members' votes
        p = s.scalars(select(Payout).where(Payout.order_id == c.oid, Payout.group_id == g)).one()
        p.status, received = "approved", p.received
    release = f"/orders/{c.oid}/groups/{g}/payout/release"
    r = c.post(release, json={"actor": FED})
    assert r.status_code == 409 and "short" in r.json()["detail"]  # the first group's release used the money so far
    c.post(f"/orders/{c.oid}/buyer-payments", json={"actor": FED, "amount": received, "ref": "UTR3"})
    assert c.post(release, json={"actor": FED}).status_code == 200
