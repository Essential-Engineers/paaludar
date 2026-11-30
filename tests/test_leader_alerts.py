"""L-07: the leader is told about absences, members behind and members not reached, without looking.
Against Postgres with a fake clock; calls are simulated and exotel.dial fails the test if reached."""

import json
from datetime import date, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import alerts, calls, production, scheduler
from paaludar.api.main import app
from paaludar.core import schedule
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.ivr import dialog
from paaludar.ivr.scripts import PROMPTS
from paaludar.models import Call, CallJob, Event, Member, Order
from paaludar.seed import seed
from paaludar.telephony import exotel

DAY = date(2026, 11, 25)
NEXT = DAY + timedelta(days=1)
G = "SIM-SHG-01"
M = {i: f"{G}-M{i:02d}" for i in range(1, 11)}  # M01 leads the group


def at(h: int, m: int = 0, day: date = DAY):
    return schedule.at(day, time(h, m))


@pytest.fixture(scope="module")
def oid():
    seed()
    c = TestClient(app)
    oid = c.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    c.post(f"/orders/{oid}/split", json={"today": DAY.isoformat()})
    c.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    c.post(f"/orders/{oid}/groups/{G}/split", json={"leader": M[1], "today": DAY.isoformat()})
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        if a["member"].startswith(G):
            c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    return oid


@pytest.fixture(autouse=True)
def no_dialling(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a test tried to ring a phone")
    monkeypatch.setattr(exotel, "dial", refuse)


def _leader_jobs(s, day=NEXT):
    return s.scalars(select(CallJob).where(CallJob.flow == "leader", CallJob.day == day).order_by(CallJob.attempt)).all()


def test_the_leader_hears_the_evening_on_a_morning_call(oid):
    with SessionLocal() as s:
        o = s.get(Order, oid)
        production.record_absence(s, o, M[3], NEXT, 2, "illness")  # on her own call
        production.record_absence(s, o, M[4], NEXT, 1, "farm work", actor=M[1])  # her leader knows already
        production.record_absence(s, o, M[1], NEXT, 1, "family event")  # the leader herself
        for i in range(5, 11):
            production.record_checkin(s, o, M[i], DAY, 40, channel="leader")
        s.commit()
        for h, m in [(19, 0), (19, 11), (19, 31), (19, 42), (20, 2), (20, 13)]:  # nobody else answers
            scheduler.tick(s, at(h, m))
        assert {j.member_id for j in scheduler.gave_up(s, DAY)} == {M[1], M[2], M[3], M[4]}

        items = alerts.pending(s, o, G, DAY)
        kinds = {(i["kind"], i["member"]) for i in items}
        assert ("away", M[3]) in kinds and ("away", M[4]) not in kinds
        assert {m for k, m in kinds if k == "unreached"} == {M[2], M[3], M[4]}
        assert all(i["member"] != M[1] for i in items)  # never about herself

        assert scheduler.tick(s, at(8, 0, NEXT))["planned"] == 0  # not time yet
        assert not schedule.in_leader_round(at(19, 0, NEXT))  # never beside her own evening call
        assert scheduler.tick(s, at(8, 30, NEXT))["planned"] == 1
        job = _leader_jobs(s)[0]
        assert job.member_id == M[1] and job.status == "placed"
        call = s.get(Call, job.call_id)
        names = {m.id: m.name for m in s.scalars(select(Member).where(Member.group_id == G))}
        assert names[M[2]] in call.state["say"] and f"{names[M[3]]} ಅವರು 2 ದಿನ" in call.state["say"]  # she speaks Kannada
        assert "illness" not in json.dumps(call.state)  # whoever answers her phone hears the call

        scheduler.tick(s, at(8, 41, NEXT))  # she didn't answer: not told, tried again
        first, retry = _leader_jobs(s)
        assert first.status == "missed" and retry.due_at == at(9, 1, NEXT)
        assert alerts.pending(s, o, G, DAY)
        scheduler.tick(s, at(9, 1, NEXT))
        call = s.get(Call, _leader_jobs(s)[1].call_id)
        assert names[M[2]] in calls.call_input(s, call, speech="again").say
        assert calls.call_input(s, call, digits="1").done
        s.commit()
        assert alerts.pending(s, o, G, DAY) == []
        told = s.scalars(select(Event).where(Event.kind == "leader.told")).one()
        assert told.payload["actor"] == M[1] and "illness" not in json.dumps(told.payload)
        scheduler.tick(s, at(9, 20, NEXT))
        assert _leader_jobs(s)[1].status == "answered"
    fed = TestClient(app).get("/dashboard/federation", params={"order_id": oid, "day": NEXT.isoformat()}).json()
    assert fed["calls_tonight"] == {} and fed["leaders_unreached"] == []  # her morning call isn't "tonight"


def test_behind_is_told_again_only_when_it_grows_and_once_when_she_catches_up(oid, monkeypatch):
    short = {M[2]: 0}
    monkeypatch.setattr(alerts, "progress_report", lambda s, o, day: [
        {"group": G, "member": M[i], "short": short.get(M[i], 0)} for i in range(1, 11)])
    heard = []
    with SessionLocal() as s:
        o = s.get(Order, oid)
        for n in (3, 8, 10, 12, 13, 0, 4, 6):  # her shortfall on successive days
            short[M[2]] = n
            mine = [i for i in alerts.pending(s, o, G, NEXT) if i["member"] == M[2]]
            alerts.told(s, o, G, NEXT, mine, "test")
            heard += [(i["kind"], i["short"]) for i in mine]
        s.rollback()
    assert heard == [("behind", 8), ("behind", 13), ("caught_up", 0), ("behind", 6)]


def test_read_on_the_dashboard_means_no_call(oid):
    with SessionLocal() as s:
        production.record_absence(s, s.get(Order, oid), M[5], NEXT + timedelta(days=1), 3, "illness")
        s.commit()
    c = TestClient(app)
    v = c.get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": NEXT.isoformat()}).json()
    assert [(n["kind"], n["member"], n["reason"]) for n in v["not_told"]] == [("away", M[5], "illness")]
    keys = [n["key"] for n in v["not_told"]]
    r = c.post(f"/orders/{oid}/groups/{G}/alerts/seen", json={"day": NEXT.isoformat(), "keys": keys[:1]}).json()
    assert r["told"] == 1 and len(r["not_told"]) == len(keys) - 1
    r = c.post(f"/orders/{oid}/groups/{G}/alerts/seen", json={"day": NEXT.isoformat(), "keys": keys + ["made-up"]}).json()
    assert r["told"] == len(keys) - 1 and r["not_told"] == []
    morning = NEXT + timedelta(days=1)
    r = c.post("/calls", json={"flow": "leader", "member_id": M[1], "order_id": oid, "day": morning.isoformat()})
    assert r.status_code == 409 and "nothing new" in r.json()["detail"]
    r = c.post("/calls", json={"flow": "leader", "member_id": M[2], "order_id": oid, "day": morning.isoformat()})
    assert r.status_code == 409 and "not a group leader" in r.json()["detail"]
    with SessionLocal() as s:
        assert scheduler.plan_leaders(s, morning) == 0


def test_leader_call_words():
    ctx = {"name": "Lakshmi", "product": "cloth bag", "items": [
        {"kind": "away", "name": "Asha", "days": 1}, {"kind": "behind", "name": "Gowri", "short": 12},
        {"kind": "caught_up", "name": "Roopa"}, {"kind": "unreached", "name": "Shanta"},
        {"kind": "unreached", "name": "Kamala"}, {"kind": "unreached", "name": "Rani"}]}
    call = dialog.new_call("leader", "en", ctx)
    first = dialog.step(call).say
    assert "Asha will be away for a day." in first and "Gowri is 12 pieces behind" in first
    assert "Roopa has caught up." in first and "could not reach Shanta, Kamala and Rani last" in first
    assert "Gowri is 12" in dialog.step(call, digits="3").say  # again
    assert not dialog.step(call, digits="2").done  # not a yes: asked again
    for said in ("one", "three", "twelve"):  # a number said back is never a keypress
        assert dialog.step(call, speech=said).effect is None and call["state"] == "heard"
        call["tries"] = 0
    assert dialog.step(call, speech="yes").effect == ("leader.told", {})
    for lang in ("kn", "hi"):
        assert {k for k in PROMPTS["en"] if k.startswith("leader") or k == "hint_heard"} <= set(PROMPTS[lang])


def test_a_leader_not_reached_is_shown_apart_from_members(oid):
    later = NEXT + timedelta(days=2)
    with SessionLocal() as s:
        production.record_absence(s, s.get(Order, oid), M[6], later, 1, "farm work")
        s.commit()
        for h, m in [(8, 30), (8, 41), (9, 1), (9, 12), (9, 32), (9, 43)]:  # she never answers
            scheduler.tick(s, at(h, m, later))
        assert [j.note for j in _leader_jobs(s, later)][-1] == scheduler.LEADER_GAVE_UP
    fed = TestClient(app).get("/dashboard/federation", params={"order_id": oid, "day": later.isoformat()}).json()
    assert fed["leaders_unreached"] == [{"member": M[1], "group": G}] and fed["unreached"] == []
    v = TestClient(app).get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": later.isoformat()}).json()
    assert not any(m["unreached"] for m in v["members"])
