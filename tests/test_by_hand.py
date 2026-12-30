"""A first real order with no calls and no payout provider: members hear their pay and vote on a signed-in
phone with their own PIN, and the federation pays from its own bank and records each payment. Signed in."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from paaludar.core.money import rupees
from paaludar.core.schedule import IST
from paaludar.db import Settings, SessionLocal, settings
from paaludar.models import Event, Federation, Member, PayoutLine
from paaludar.payers import ManualPayer, SimulatedPayer, payer
from paaludar.seed import SIM_PIN, seed

from test_auth import LEAD1, LEAD3, OB, VIEWER, signin

G = "SIM-SHG-01"
M = {i: f"{G}-M{i:02d}" for i in range(1, 11)}


def _today():
    return datetime.now(IST).date()


@pytest.fixture(scope="module")
def w(real_auth):
    """One group's order, delivered and closed, on a site where the federation pays by hand."""
    seed()
    with SessionLocal.begin() as s:
        s.add(Federation(id="SIM-CLF-02", name="Another federation (simulated)"))
        cash = s.get(Member, M[2])
        cash.upi_id = cash.bank_account = cash.bank_ifsc = None  # she has no account at all
    old, settings.payments = settings.payments, "manual"

    class W:
        ob, leader = signin(OB), signin(LEAD1)
    w = W()

    def ok(r):
        assert r.status_code == 200, r.text
        return r.json()
    w.ok = ok
    today = _today()
    w.o = o = ok(w.ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag",
                 "quantity": 1_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18), "checked": False,
                 "due": (today + timedelta(days=30)).isoformat()}))["id"]
    ok(w.ob.post(f"/orders/{o}/quote", json={"daily_wage": rupees(400)}))
    ok(w.ob.post(f"/orders/{o}/split", json={}))
    ok(w.ob.post(f"/orders/{o}/split/approve", json={}))
    w.g = f"/orders/{o}/groups/{G}"
    ok(w.leader.post(f"{w.g}/split", json={}))
    sent = 0
    for a in ok(w.ob.get(f"/orders/{o}"))["assignments"]:
        if a["member"].startswith(G):
            ok(w.leader.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]}))
            if a["proposed"]:
                ok(w.leader.post(f"/orders/{o}/handovers", json={"member_id": a["member"], "handed_in": a["proposed"], "passed": a["proposed"]}))
            sent += a["proposed"]
    ok(w.ob.post(f"{w.g}/receipt", json={"day": today.isoformat(), "sent": sent, "accepted": sent}))
    ok(w.ob.post(f"{w.g}/close", json={}))
    report = ok(w.leader.post(f"{w.g}/payout", json={"fund_bp": 1000}))
    ok(w.leader.post(f"{w.g}/payout/vote", json={}))
    w.line = {x["member"]: x["line"] for x in report["statements"]}
    ok(w.ob.post(f"/orders/{o}/buyer-payments", json={"amount": report["received"], "ref": "UTR-BUYER-1"}))
    yield w
    settings.payments = old


def view(w):
    v = w.ok(w.ob.get("/dashboard/federation", params={"order_id": w.o, "day": _today().isoformat()}))
    return next(g for g in v["groups"] if g["id"] == G)


def test_a_wrong_pin_shows_nothing_and_locks_after_five(w):
    url = f"/payout-lines/{w.line[M[3]]}/in-person"
    for i in range(5):
        r = w.ok(w.leader.post(url, json={"pin": "9999"}))
        assert not r["ok"] and r["locked"] == (i == 4) and "statement" not in r
    assert "locked" in w.leader.post(url, json={"pin": SIM_PIN}).json()["detail"]
    w.ok(w.leader.post(f"/members/{M[3]}/pin", json={"pin": "4821"}))
    assert w.ok(w.leader.post(url, json={"pin": "4821"}))["ok"]


def test_nobody_votes_without_seeing_her_own_numbers_first(w):
    r = w.leader.post(f"/payout-lines/{w.line[M[4]]}/in-person", json={"pin": SIM_PIN, "vote": "approve"})
    assert r.status_code == 409 and "not heard" in r.json()["detail"]


def test_only_her_leader_or_her_federation_can_open_it(w):
    url = f"/payout-lines/{w.line[M[4]]}/in-person"
    assert signin(LEAD3).post(url, json={"pin": SIM_PIN}).status_code == 403
    assert signin(VIEWER).post(url, json={"pin": SIM_PIN}).status_code == 403


def test_she_reads_her_pay_in_her_language_and_votes(w):
    for m in list(w.line)[:5]:
        url, key = f"/payout-lines/{w.line[m]}/in-person", "4821" if m == M[3] else SIM_PIN
        r = w.ok(w.leader.post(url, json={"pin": key}))
        assert r["statement"]["share_inr"] and r["words"]["vote_yes"] and str(r["statement"]["paid_pieces"]) in r["text"]
        assert view(w)["payout"]["status"] == "voting"
        w.ok(w.leader.post(url, json={"pin": key, "vote": "approve"}))
    last = list(w.line)[5]
    w.ok(w.ob.post(f"/payout-lines/{w.line[last]}/in-person", json={"pin": SIM_PIN}))
    w.ok(w.ob.post(f"/payout-lines/{w.line[last]}/in-person", json={"pin": SIM_PIN, "vote": "approve"}))
    p = view(w)["payout"]
    assert p["status"] == "approved" and len(p["in_person"]) == 6 and p["by_hand"]
    with SessionLocal() as s:
        assert s.get(PayoutLine, w.line[M[1]]).voted_via == f"in person:{M[1]}"
        votes = s.scalars(select(Event).where(Event.kind == "payout.vote")).all()
        assert {e.payload["via"].split(":")[0] for e in votes} == {"in person"}
        assert not any(SIM_PIN == str(v) for e in s.scalars(select(Event)) for v in e.payload.values())


def test_release_moves_no_money_and_marks_nobody_paid(w):
    w.ok(w.ob.post(f"{w.g}/payout/release", json={}))
    p = view(w)["payout"]
    assert p["status"] == "approved" and p["paid_members"] == 0 and not p["failed"]
    assert len(p["to_pay"]) == p["members"] + 1  # and the group fund
    assert next(x for x in p["to_pay"] if x["member"] == M[2])["method"] == "none"


def pid(w, member):
    return next(x["id"] for x in view(w)["payout"]["to_pay"] if x["member"] == member)


def test_only_the_federation_sees_a_full_account_and_each_look_is_recorded(w):
    d = pid(w, M[1])
    assert w.leader.post(f"/payments/{d}/account", json={}).status_code == 403
    r = w.ok(w.ob.post(f"/payments/{d}/account", json={}))
    assert "@" in r["upi_id"] and "*" not in r["upi_id"]
    with SessionLocal() as s:
        seen = s.scalars(select(Event).where(Event.kind == "account.viewed")).all()
        assert [e.payload["member"] for e in seen] == [M[1]] and r["upi_id"] not in str([e.payload for e in seen])


def test_a_transfer_needs_its_own_bank_reference(w):
    a, b = pid(w, M[1]), pid(w, M[3])
    paid = lambda d, **kw: w.ob.post(f"/payments/{d}/paid", json={"how": "upi", **kw})  # noqa: E731
    assert paid(a).status_code == 409 and paid(a, ref="abc").status_code == 409 and paid(a, ref="PAIDBYUPI").status_code == 409
    assert paid(a, ref="612345678901", day=(_today() + timedelta(days=1)).isoformat()).status_code == 409
    assert w.ok(paid(a, ref="6123 4567 8901")) == {"ok": True}
    assert "already recorded for" in paid(b, ref="612345678901").json()["detail"]
    assert "already recorded" in paid(a, ref="612345678902").json()["detail"]
    assert view(w)["payout"]["paid_members"] == 1
    st = {x["member"]: x for x in w.ok(w.leader.get(w.g + "/payout"))["statements"]}
    assert st[M[1]]["payment"]["ref"] == "612345678901" and st[M[3]]["payment"]["status"] == "processing"


def test_cash_needs_her_pin(w):
    d = pid(w, M[2])
    assert w.ob.post(f"/payments/{d}/paid", json={"how": "upi", "ref": "612345678903"}).status_code == 409  # no account
    assert not w.ok(w.ob.post(f"/payments/{d}/paid", json={"how": "cash", "pin": "0000"}))["ok"]
    assert not w.ok(w.ob.post(f"/payments/{d}/paid", json={"how": "cash"}))["ok"]
    assert w.ok(w.ob.post(f"/payments/{d}/paid", json={"how": "cash", "pin": SIM_PIN}))["ok"]
    fund = pid(w, None)
    assert w.ob.post(f"/payments/{fund}/paid", json={"how": "cash", "pin": SIM_PIN}).status_code == 409


def test_a_payment_that_failed_or_came_back_is_paid_again(w):
    d = pid(w, M[3])
    w.ok(w.ob.post(f"/payments/{d}/unpaid", json={"reason": "wrong UPI ID"}))
    assert [f["member"] for f in view(w)["payout"]["failed"]] == [M[3]]
    w.ok(w.ob.post(f"/payout-lines/{w.line[M[3]]}/retry", json={}))
    n = 700000000000
    for x in view(w)["payout"]["to_pay"]:
        n += 1
        w.ok(w.ob.post(f"/payments/{x['id']}/paid", json={"how": "bank" if x["method"] == "bank" else "upi", "ref": str(n)}))
    p = view(w)["payout"]
    assert p["status"] == "paid" and p["paid_members"] == p["members"] and not p["to_pay"]
    back = next(x for x in p["paid_by_hand"] if x["member"] == M[4])
    w.ok(w.ob.post(f"/payments/{back['id']}/unpaid", json={"reason": "account closed"}))
    p = view(w)["payout"]
    assert p["status"] == "approved" and "came back" in p["failed"][0]["reason"]
    w.ok(w.ob.post(f"/payout-lines/{w.line[M[4]]}/retry", json={}))
    w.ok(w.ob.post(f"/payments/{pid(w, M[4])}/paid", json={"how": "bank", "ref": "HDFC0000123456"}))
    assert view(w)["payout"]["status"] == "paid"
    assert w.ok(w.ob.get("/ledger/verify"))["intact"]


def test_who_entered_a_new_account_cannot_have_it_confirmed_on_her_own_phone(w):
    acc, here = f"/members/{M[5]}/payout-account", f"/members/{M[5]}/payout-account/in-person"
    assert w.ok(w.leader.put(acc, json={"upi_id": "new5@testupi"}))["pending"]
    r = w.leader.post(here, json={"pin": SIM_PIN})
    assert r.status_code == 409 and "the federation's phone" in r.json()["detail"]
    seen = w.ok(w.ob.post(here, json={"pin": SIM_PIN}))
    assert seen["to"] == "ne***@testupi" and "new5@testupi" not in str(seen)
    assert not w.ok(w.ob.post(here, json={"pin": "0000", "accept": True}))["ok"]
    assert w.ok(w.ob.post(here, json={"pin": SIM_PIN, "accept": True}))["accepted"]
    with SessionLocal() as s:
        assert s.get(Member, M[5]).upi_id == "new5@testupi"


def test_a_real_site_never_pretends_to_pay():
    good = {"cookie_secure": True, "api_docs": False, "_env_file": None}
    for env in ("production", "staging"):
        assert Settings(paaludar_env=env, payments="", **good).pays_by_hand
        with pytest.raises(ValueError, match="PAYMENTS=simulated"):
            Settings(paaludar_env=env, payments="simulated", **good)
    assert not Settings(paaludar_env="demo", paaludar_demo=True, **good, **dict.fromkeys(("sarvam_api_key", "lyzr_api_key", "exotel_api_key"), "")).pays_by_hand


def test_payer_follows_the_setting(monkeypatch):
    monkeypatch.setattr(settings, "payments", "manual")
    assert isinstance(payer(), ManualPayer)
    monkeypatch.setattr(settings, "payments", "simulated")
    assert isinstance(payer(), SimulatedPayer)
