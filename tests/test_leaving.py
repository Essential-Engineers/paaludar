"""A member withdraws: no more work or calls, paid what she is owed, then her details are gone. Also her
details put right, and another leader for a group. Signed in."""

from datetime import timedelta

import pytest
from sqlalchemy import select, text

from paaludar import calls, leaving, scheduler
from paaludar.db import SessionLocal, engine
from paaludar.models import Assignment, Call, CallJob, Event, Group, Member, User
from paaludar.seed import SIM_PIN
from paaludar.services import WorkflowError

from test_auth import LEAD1, LEAD3, signin
from test_by_hand import G, M, _today, w  # noqa: F401  the delivered order, as a fixture

G3 = "SIM-SHG-03"


def events(kind):
    with SessionLocal() as s:
        return [e.payload for e in s.scalars(select(Event).where(Event.kind == kind))]


def status(m):
    with SessionLocal() as s:
        return s.get(Member, m).status


def test_only_her_leader_or_her_federation_and_never_the_leader_herself(w):  # noqa: F811
    assert w.leader.post(f"/members/{G3}-M02/leave", json={}).status_code == 403
    r = w.leader.post(f"/members/{M[1]}/leave", json={})
    assert r.status_code == 409 and "another leader first" in r.json()["detail"]


def test_with_nothing_owed_her_details_go_at_once_and_she_can_come_back(w):  # noqa: F811
    lead3, m = signin(LEAD3), f"{G3}-M04"
    with SessionLocal() as s:
        name, phone = s.get(Member, m).name, s.get(Member, m).phone
    assert w.ok(lead3.post(f"/members/{m}/leave", json={})) == {"removed": True, "waits_for_orders": []}
    with engine.connect() as c:
        row = c.execute(text("SELECT * FROM members WHERE id = :m"), {"m": m}).mappings().one()
    assert row["status"] == "left" and row["name"] == leaving.NO_NAME and row["phone"] == ""
    assert not any(row[k] for k in ("upi_id", "bank_account", "bank_ifsc", "account_tag", "pin_hash", "measured_rate"))
    assert name not in str(events("member.leaving") + events("member.details_removed"))
    assert m not in [x["id"] for x in w.ok(lead3.get(f"/groups/{G3}/members"))["members"]]
    assert lead3.post(f"/members/{m}/pin", json={"pin": "1234"}).status_code == 409
    assert lead3.put(f"/members/{m}/payout-account", json={"upi_id": "a@testupi"}).status_code == 409
    assert lead3.post(f"/members/{m}/details", json={"name": "X", "language": "kn"}).status_code == 409
    back = {"id": m, "name": name, "phone": phone, "language": "hi", "trades": ["tailoring"], "declared_rate": 20, "consent": True}
    assert w.ok(lead3.post(f"/groups/{G3}/members", json=back))["status"] == "pending"
    assert lead3.post(f"/groups/{G3}/members", json=back).status_code == 409  # already here


def test_one_who_is_owed_pay_keeps_her_details_until_she_is_paid(w):  # noqa: F811
    her = M[3]
    r = w.ok(w.leader.post(f"/members/{her}/leave", json={}))
    assert r == {"removed": False, "waits_for_orders": [w.o]} and status(her) == "leaving"
    assert w.leader.post(f"/members/{her}/leave", json={}).status_code == 409
    with SessionLocal() as s:
        with pytest.raises(WorkflowError, match="no more calls"):
            calls.start_call(s, "statement", her, w.o, _today())
        assert scheduler.not_needed(s, CallJob(member_id=her, order_id=w.o, flow="statement", day=_today())) == "she asked for no more calls"
        s.rollback()
        s.add(Call(member_id=her, order_id=w.o, flow="checkin", day=_today(), state={"say": "her words"}, dialled="+919000000003"))
        s.commit()

    # She still hears her pay and votes, on her leader's phone, and is paid like the others.
    lines = {x["member"]: x["line"] for x in w.ok(w.leader.get(f"{w.g}/payout"))["statements"]}
    for m in [her] + [x for x in lines if x != her][:len(lines) // 2]:
        w.ok(w.leader.post(f"/payout-lines/{lines[m]}/in-person", json={"pin": SIM_PIN}))
        assert w.ok(w.leader.post(f"/payout-lines/{lines[m]}/in-person", json={"pin": SIM_PIN, "vote": "approve"}))["ok"]
    w.ok(w.ob.post(f"{w.g}/payout/release", json={}))
    view = w.ok(w.ob.get(f"/dashboard/federation?order_id={w.o}&day={_today()}"))
    pay = next(g for g in view["groups"] if g["id"] == G)["payout"]["to_pay"]
    for i, d in enumerate(pay):
        assert status(her) == "leaving"
        body = {"how": "cash", "pin": SIM_PIN} if d["method"] == "none" else {"how": "upi", "ref": f"99000000{i:04d}"}
        assert w.ok(w.ob.post(f"/payments/{d['id']}/paid", json=body))["ok"]
    assert status(her) == "left"  # with the last payment, in the same step
    with SessionLocal() as s:
        c = s.scalars(select(Call).where(Call.member_id == her)).one()
        assert c.state == {} and c.dialled is None and s.get(Member, her).upi_id is None
    after = w.ok(w.ob.get(f"{w.g}/payout"))
    line = next(x for x in after["statements"] if x["member"] == her)
    assert after["status"] == "paid" and line["share_inr"] != "0" and line["name"] == leaving.NO_NAME  # her pay stays in the record
    mine = next(d for d in pay if d["member"] == her)
    r = w.ob.post(f"/payments/{mine['id']}/unpaid", json={"reason": "account closed"})
    assert r.status_code == 409 and "outside the app" in r.json()["detail"]
    assert w.ok(w.ob.get("/ledger/verify"))["intact"]


def test_pieces_she_never_agreed_to_go_to_the_others(w):  # noqa: F811
    o = w.ok(w.ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "B", "product": "cloth bag", "quantity": 1_000,
        "price_per_piece": 4800, "material_per_piece": 1800, "checked": False, "due": (_today() + timedelta(days=30)).isoformat()}))["id"]
    w.ok(w.ob.post(f"/orders/{o}/quote", json={"daily_wage": 40000}))
    w.ok(w.ob.post(f"/orders/{o}/split", json={}))
    w.ok(w.ob.post(f"/orders/{o}/split/approve", json={}))
    w.ok(w.leader.post(f"/orders/{o}/groups/{G}/split", json={}))
    with SessionLocal() as s:
        a = s.scalars(select(Assignment).where(Assignment.order_id == o, Assignment.member_id.in_([M[4], M[5], M[6]]), Assignment.proposed > 0)).first()
        her = a.member_id
    assert w.ok(w.leader.post(f"/members/{her}/leave", json={}))["removed"]
    with SessionLocal() as s:
        a = s.get(Assignment, a.id)
        assert a.status == "declined" and a.accepted == 0
    w.ok(w.leader.get(f"/dashboard/leader?order_id={o}&group_id={G}&day={_today()}"))


def test_her_details_put_right_without_saying_what_they_were(w):  # noqa: F811
    m = M[7]
    with SessionLocal() as s:
        old = s.get(Member, m).phone
    assert w.ok(w.leader.post(f"/members/{m}/details", json={"name": "Rekha K", "phone": "", "language": "hi"}))["name"] == "Rekha K"
    with SessionLocal() as s:
        assert s.get(Member, m).phone == old
    assert w.leader.post(f"/members/{m}/details", json={"name": "Rekha K", "phone": "123", "language": "hi"}).status_code == 409
    w.ok(w.leader.post(f"/members/{m}/details", json={"name": "Rekha K", "phone": "98450 11111", "language": "hi"}))
    said = [{k: e[k] for k in e if k != "actor"} for e in events("member.corrected") if e["member"] == m]
    assert said == [{"member": m, "changed": ["language", "name"]}, {"member": m, "changed": ["phone"]}]
    assert signin(LEAD3).post(f"/members/{m}/details", json={"name": "X", "language": "kn"}).status_code == 403


def test_a_group_gets_another_leader_who_signs_in_and_the_old_one_no_longer_can(w):  # noqa: F811
    body = {"member_id": M[8], "password": "temporary-1"}
    assert w.leader.post(f"/groups/{G}/leader", json=body).status_code == 403
    assert w.ob.post(f"/groups/{G}/leader", json={**body, "member_id": f"{G3}-M02"}).status_code == 409
    w.ok(w.ob.post(f"/groups/{G}/leader", json=body))
    assert w.leader.get("/auth/me").status_code == 401  # signed out at once
    with SessionLocal() as s:
        assert s.get(Group, G).leader_id == M[8]
        u = s.scalars(select(User).where(User.member_id == M[8])).one()
        assert u.active and u.must_change_password and u.role == "leader"
        phone = u.phone
    new = signin(phone, "temporary-1")
    assert [g["id"] for g in w.ok(new.get("/auth/me"))["groups"]] == [G]
    assert w.ok(w.ob.post(f"/members/{M[1]}/leave", json={}))["removed"]  # now she may leave
    with SessionLocal() as s:
        assert not s.scalars(select(User).where(User.phone == LEAD1)).first()
    assert w.ob.post(f"/groups/{G}/leader", json={"member_id": M[1], "password": "temporary-2"}).status_code == 409
