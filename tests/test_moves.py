"""An order never gets stuck on one member: her pieces can move, be freed, or go back to the federation."""

from datetime import date, datetime

import pytest
from sqlalchemy import select
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin

from paaludar import calls, moves, scheduler, timeline
from paaludar.core.schedule import IST
from paaludar.db import SessionLocal, settings
from paaludar.models import Assignment, CallJob, Event, Group, Member, Order, Transfer
from paaludar.seed import seed

DAY, G = "2026-12-01", "SIM-SHG-01"
ME, A, B, C = (f"{G}-M0{i}" for i in range(1, 5))


@pytest.fixture
def split(real_auth, monkeypatch):
    """A group's share split among its members; nobody has answered."""
    monkeypatch.setattr(settings, "paaludar_demo", True)
    seed()
    ob, lead = signin(OB), signin(LEAD1)
    oid = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Test buyer", "product": "cloth bags", "quantity": 1200,
                                   "price_per_piece": 4800, "material_per_piece": 1800, "due": "2026-12-20"}).json()["id"]
    url = f"/orders/{oid}"
    for path, body in (("/quote", {"daily_wage": 40000}), ("/split", {"today": DAY}), ("/split/approve", {})):
        ob.post(url + path, json=body).raise_for_status()
    lead.post(f"{url}/groups/{G}/split", json={"today": DAY}).raise_for_status()
    return ob, lead, oid


def rows(oid):
    with SessionLocal() as s:
        return {a.member_id: a for a in s.scalars(select(Assignment).join(Member).where(
            Assignment.order_id == oid, Member.group_id == G))}


def answer(lead, a, n=None, **kw):
    return lead.post(f"/assignments/{a.id}/respond", json={"accept": a.proposed if n is None else n, "day": DAY} | kw)


def stage(lead, oid, day=DAY):
    v = lead.get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": day}).json()
    return v["stage"]["stage"], v


@pytest.fixture
def working(split):
    ob, lead, oid = split
    for a in rows(oid).values():
        answer(lead, a).raise_for_status()
    return ob, lead, oid


def total(oid):
    with SessionLocal() as s:
        o = s.get(Order, oid)
        share = next(gs.proposed for gs in o.shares if gs.group_id == G)
        return sum(a.accepted or 0 for a in rows(oid).values()), share, o.reserve


def test_an_absent_members_pieces_move_only_when_someone_agrees(working):
    ob, lead, oid = working
    url = f"/orders/{oid}"
    lead.post(url + "/checkins", json={"member_id": A, "day": DAY, "made": 5}).raise_for_status()
    lead.post(url + "/absences", json={"member_id": A, "start": "2026-12-02", "days": 15, "reason": "illness"}).raise_for_status()
    before = rows(oid)
    path = f"{url}/members/{A}/moves"
    o = lead.get(path, params={"day": DAY}).json()
    assert o["left"] == before[A].accepted - 5 and A not in {p["id"] for p in o["people"]}
    assert signin(LEAD3).get(path, params={"day": DAY}).status_code == 403
    assert signin(VIEWER).post(path, json={"offers": {B: 1}}).status_code == 403
    assert lead.post(path, json={"offers": {B: o["left"] + 1}, "day": DAY}).status_code == 409
    assert lead.post(path, json={"offers": {A: 1}, "day": DAY}).status_code == 409
    assert lead.post(path, json={"offers": {}, "day": DAY}).status_code == 409

    first, second = lead.post(path, json={"offers": {B: 6, C: 4}, "day": DAY}).json()
    assert rows(oid)[A].accepted == before[A].accepted  # nothing moved yet
    after = lead.get(path, params={"day": DAY}).json()
    assert after["left"] == o["left"] - 10 and {B, C}.isdisjoint(p["id"] for p in after["people"])
    assert any(c["flow"] == "offer" for m in stage(lead, oid)[1]["members"] if m["id"] == B for c in m["calls"])
    # the evening round rings both
    with SessionLocal() as s:
        scheduler.plan_round(s, date(2026, 12, 1))
        assert set(s.scalars(select(CallJob.member_id).where(CallJob.flow == "offer"))) == {B, C}
        s.rollback()
    lead.post(f"/transfers/{first['id']}/respond", json={"accept": True, "day": DAY}).raise_for_status()
    lead.post(f"/transfers/{second['id']}/respond", json={"accept": False, "day": DAY}).raise_for_status()
    now = rows(oid)
    assert now[B].accepted == before[B].accepted + 6 and now[C].accepted == before[C].accepted
    assert now[A].accepted == before[A].accepted - 6 and total(oid)[0] == sum(a.accepted for a in before.values())
    people = {p["id"]: p for p in lead.get(path, params={"day": DAY}).json()["people"]}
    assert people[C]["declined"] and people[C]["suggest"] == 0  # not suggested again
    # an unanswered offer can be taken back
    t = lead.post(path, json={"offers": {B: 3}, "day": DAY}).json()[0]
    lead.post(f"/transfers/{t['id']}/withdraw").raise_for_status()
    assert lead.post(f"/transfers/{t['id']}/respond", json={"accept": True}).status_code == 409
    assert ob.get("/ledger/verify").json()["intact"]


def test_a_giver_is_not_asked_for_more_and_a_freed_member_is_not_counted_as_answering(split):
    _, lead, oid = split
    mine = rows(oid)
    for who in (ME, A, B):
        answer(lead, mine[who]).raise_for_status()
    t = lead.post(f"/orders/{oid}/members/{ME}/moves", json={"offers": {A: 2}, "day": DAY}).json()[0]
    lead.post(f"/transfers/{t['id']}/respond", json={"accept": True, "day": DAY}).raise_for_status()
    given = rows(oid)[ME].accepted
    assert given == mine[ME].proposed - 2
    lead.post(f"/assignments/{mine[C].id}/free", json={"why": "no_answer", "day": DAY}).raise_for_status()
    assert (rows(oid)[ME].proposed, rows(oid)[ME].status) == (given, "accepted")
    with SessionLocal() as s:
        text = " ".join(x["text"] for x in timeline.today(s, s.get(Order, oid), datetime.now(IST).date(), G))
    assert "could not be reached" in text and "3 members answered" in text and "said no" not in text


def test_giving_pieces_back_puts_them_in_the_reserve(working):
    ob, lead, oid = working
    committed, share, reserve = total(oid)
    back = lead.post(f"/orders/{oid}/groups/{G}/give-back", json={"member_id": A}).json()["pieces"]
    c2, s2, r2 = total(oid)
    assert rows(oid)[A].accepted == 0 and back > 0 and (s2, r2) == (share - back, reserve + back) and c2 < committed
    assert lead.post(f"/orders/{oid}/groups/{G}/give-back", json={}).status_code == 409  # members have all of what is left
    st, v = stage(lead, oid)
    assert st == "making" and v["uncovered"] == 0


def test_a_silent_member_does_not_hold_up_the_group(split):
    ob, lead, oid = split
    quiet = rows(oid)[A]
    for m, a in rows(oid).items():
        if m != A:
            answer(lead, a).raise_for_status()
    assert stage(lead, oid)[0] == "asking"
    # she is rung in the evening round, three times
    with SessionLocal() as s:
        scheduler.plan_round(s, date(2026, 12, 1))
        s.commit()
        for h, m in ((19, 5), (19, 45), (20, 20), (20, 50)):
            now = datetime(2026, 12, 1, h, m, tzinfo=IST)
            scheduler.run_due(s, now, members={A})
            for j in s.scalars(select(CallJob).where(CallJob.status == "placed", CallJob.flow == "accept")):
                assert s.get(calls.Call, j.call_id).flow == "accept"
                j.placed_at = datetime(2026, 12, 1, 18, 0, tzinfo=IST)
            s.commit()
            scheduler.sweep(s, now)
        jobs = list(s.scalars(select(CallJob).where(CallJob.member_id == A, CallJob.flow == "accept")))
        assert len(jobs) > 1 and {j.status for j in jobs} == {"missed"} and scheduler.gave_up(s, date(2026, 12, 1))
    assert lead.post(f"/assignments/{quiet.id}/free", json={"why": "because", "day": DAY}).status_code == 409
    assert signin(LEAD3).post(f"/assignments/{quiet.id}/free", json={"why": "no_answer"}).status_code == 403
    offers = lead.post(f"/assignments/{quiet.id}/free", json={"why": "no_answer", "day": DAY}).json()["offers"]
    assert A not in offers
    st, v = stage(lead, oid)
    assert st == "making" and v["stage"]["answered"] == v["stage"]["asked"]
    assert lead.post(f"/assignments/{quiet.id}/respond", json={"accept": 1}).status_code == 409


def test_a_late_no_leaves_out_who_has_finished_or_is_away(split):
    ob, lead, oid = split
    url = f"/orders/{oid}"
    # B keeps plenty of spare capacity, then hands in; C is away; only the others may be asked.
    with SessionLocal.begin() as s:
        for a in s.scalars(select(Assignment).join(Member).where(Assignment.order_id == oid, Member.group_id == G)):
            a.capacity = a.proposed + 40
    for m, a in rows(oid).items():
        if m != A:
            answer(lead, a).raise_for_status()
    b = rows(oid)[B]
    lead.post(url + "/handovers", json={"member_id": B, "handed_in": b.accepted, "passed": b.accepted}).raise_for_status()
    lead.post(url + "/absences", json={"member_id": C, "start": DAY, "days": 9, "reason": "illness"}).raise_for_status()
    offers = answer(lead, rows(oid)[A], 0).json()["offers"]
    assert not {A, B, C} & set(offers)
    # whoever was asked for more has already said yes once: she doesn't hold the group up
    assert stage(lead, oid)[0] == "making"
    with SessionLocal() as s:
        e = s.scalars(select(Event).where(Event.kind == "member.responded").order_by(Event.seq.desc())).first()
        assert e.payload["entered_by"] == ME


def test_asked_for_more_and_silent_her_number_stands(split):
    ob, lead, oid = split
    with SessionLocal.begin() as s:
        for a in s.scalars(select(Assignment).join(Member).where(Assignment.order_id == oid, Member.group_id == G)):
            a.capacity = a.proposed + 40
    for m, a in rows(oid).items():
        if m != A:
            answer(lead, a).raise_for_status()
    with SessionLocal.begin() as s:  # plenty of time, so that the pieces are offered
        for m in s.get(Group, G).members:
            m.measured_rate = 60
    offers = answer(lead, rows(oid)[A], 0).json()["offers"]
    assert offers
    who = sorted(offers)[0]
    was = rows(oid)[who]
    assert was.status == "proposed" and was.proposed == was.accepted + offers[who]
    n = was.accepted
    lead.post(f"/orders/{oid}/handovers", json={"member_id": who, "handed_in": n, "passed": n}).raise_for_status()
    assert (rows(oid)[who].status, rows(oid)[who].accepted) == ("accepted", n)
    # another one says no to the extra: she keeps what she has
    other = sorted(offers)[1]
    a = rows(oid)[other]
    assert lead.post(f"/assignments/{a.id}/free", json={"why": "away", "day": DAY}).status_code == 200
    assert rows(oid)[other].accepted == a.accepted and rows(oid)[other].status == "accepted"


def test_when_everyone_says_no_the_share_goes_back(split):
    ob, lead, oid = split
    _, share, reserve = total(oid)
    for _ in range(4):
        for a in rows(oid).values():
            if a.status == "proposed":
                answer(lead, a, 0).raise_for_status()
    assert stage(lead, oid)[0] == "nobody"
    assert ob.post(f"/orders/{oid}/groups/{G}/receipt", json={"day": DAY, "sent": 0, "accepted": 0}).status_code == 409
    assert ob.post(f"/orders/{oid}/groups/{G}/give-back", json={}).json()["pieces"] == share
    assert total(oid) == (0, 0, reserve + share)
    assert stage(lead, oid)[0] == "returned"  # nothing more is asked of her


def test_counts_never_pass_what_she_agreed_to(working):
    ob, lead, oid = working
    url, has = f"/orders/{oid}", rows(oid)[A].accepted
    r = lead.post(url + "/checkins", json={"member_id": A, "day": DAY, "made": has + 1})
    assert r.status_code == 409 and f"only {has}" in r.json()["detail"]
    lead.post(url + "/checkins", json={"member_id": A, "day": DAY, "made": has}).raise_for_status()
    lead.post(url + "/checkins", json={"member_id": A, "day": DAY, "made": 3}).raise_for_status()  # a correction
    lead.post(url + "/checkins", json={"member_id": A, "day": "2026-12-02", "made": has - 3}).raise_for_status()
    assert lead.post(url + "/checkins", json={"member_id": A, "day": "2026-12-03", "made": 1}).status_code == 409
    assert lead.post(url + "/handovers", json={"member_id": A, "handed_in": has + 1, "passed": 1}).status_code == 409


def test_an_offer_lapses_when_either_hands_in(working):
    ob, lead, oid = working
    t = lead.post(f"/orders/{oid}/members/{A}/moves", json={"offers": {B: 2}, "day": DAY}).json()[0]
    n = rows(oid)[A].accepted
    lead.post(f"/orders/{oid}/handovers", json={"member_id": A, "handed_in": n, "passed": n}).raise_for_status()
    with SessionLocal() as s:
        assert s.get(Transfer, t["id"]).status == "lapsed" and not moves.open_moves(s, oid)


def test_a_wrong_account_is_corrected_with_her_own_yes(working):
    """The leader set her PIN, so the federation enters the account; she confirms it on a call with her PIN."""
    ob, lead, oid = working
    lead.post(f"/members/{A}/pin", json={"pin": "4321"}).raise_for_status()
    new = {"upi_id": "lata@okaxis"}
    r = lead.put(f"/members/{A}/payout-account", json=new)
    assert r.status_code == 409 and "ask the federation" in r.json()["detail"]
    assert ob.put(f"/members/{A}/payout-account", json=new).json()["pending"] is True
    with SessionLocal() as s:
        scheduler.plan_round(s, date(2026, 12, 1))
        job = s.scalars(select(CallJob).where(CallJob.flow == "account")).one()
        assert (job.member_id, job.order_id) == (A, oid) and scheduler.not_needed(s, job) is None
        s.rollback()
    turn = ob.post("/calls", json={"flow": "account", "member_id": A, "order_id": oid, "language": "en"}).json()
    assert "Your federation has asked" in turn["say"]
    for k in ("4321", "1"):
        turn = ob.post(f"/calls/{turn['call']}/input", json={"digits": k}).json()
    with SessionLocal() as s:
        assert turn["done"] and s.get(Member, A).upi_id == "lata@okaxis"
