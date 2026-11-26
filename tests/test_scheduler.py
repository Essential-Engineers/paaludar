"""The evening round and retries, against Postgres, with a fake clock. Nothing is dialled: calls are
simulated, and exotel.dial is patched to fail the test if anything tries."""

from datetime import date, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import calls, production, scheduler
from paaludar.api.main import app
from paaludar.core import schedule
from paaludar.core.money import rupees
from paaludar.db import SessionLocal
from paaludar.models import Call, CallJob, Order
from paaludar.seed import seed
from paaludar.telephony import exotel, service

DAY = date(2026, 11, 25)
G = "SIM-SHG-01"
M = {i: f"{G}-M{i:02d}" for i in range(1, 11)}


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


def _jobs(s, member, day=DAY):
    return s.scalars(select(CallJob).where(CallJob.member_id == member, CallJob.day == day,
                                           CallJob.flow == "checkin").order_by(CallJob.attempt)).all()


def test_retry_timing():
    assert schedule.next_try(at(19, 11), 1, DAY) == at(19, 31)
    assert schedule.next_try(at(20, 45), 1, DAY) is None  # 21:05 is past the cutoff
    assert schedule.next_try(at(19, 11), schedule.MAX_ATTEMPTS, DAY) is None
    assert schedule.in_round(at(19)) and not schedule.in_round(at(18, 59)) and not schedule.in_round(at(21))


def test_round_is_planned_once_and_skips_who_is_not_needed(oid):
    with SessionLocal() as s:
        order = s.get(Order, oid)
        production.record_checkin(s, order, M[3], DAY, 15, channel="leader")
        production.record_absence(s, order, M[4], DAY, 2, "illness")
        assert scheduler.tick(s, at(18, 30))["planned"] == 0  # not time yet
        out = scheduler.tick(s, at(19))
        assert out["planned"] == 10 and out["handled"] == 10
        assert scheduler.plan_round(s, DAY) == 0  # a restart plans nothing twice
        assert _jobs(s, M[3])[0].note == "already reported for the day"
        assert _jobs(s, M[4])[0].note == "away that day"
        placed = [j for j in s.scalars(select(CallJob).where(CallJob.day == DAY)) if j.status == "placed"]
        assert len(placed) == 8 and all(s.get(Call, j.call_id).dialled is None for j in placed)  # simulated


def test_missed_calls_are_retried_the_same_evening_then_given_up(oid):
    with SessionLocal() as s:
        call = s.get(Call, _jobs(s, M[5])[0].call_id)  # M05 answers the simulated call and keys her count
        calls.call_input(s, call, digits="12#")
        assert calls.call_input(s, call, digits="1").done
        s.commit()

        scheduler.tick(s, at(19, 11))  # 10 minutes with no answer: missed
        assert _jobs(s, M[5])[0].status == "answered" and len(_jobs(s, M[5])) == 1
        first, retry = _jobs(s, M[2])
        assert first.status == "missed" and retry.reason == "retry" and retry.due_at == at(19, 31)

        production.record_checkin(s, s.get(Order, oid), M[6], DAY, 9, channel="leader")  # her leader, meanwhile
        s.commit()
        scheduler.tick(s, at(19, 31))
        assert _jobs(s, M[6])[1].status == "skipped" and _jobs(s, M[6])[1].note == "already reported for the day"
        assert _jobs(s, M[2])[1].status == "placed"

        scheduler.tick(s, at(19, 42))
        scheduler.tick(s, at(20, 2))
        scheduler.tick(s, at(20, 13))  # the third try is missed too
        assert [j.status for j in _jobs(s, M[2])] == ["missed", "missed", "missed"]
        unreached = {j.member_id for j in scheduler.gave_up(s, DAY)}
        assert M[2] in unreached and M[5] not in unreached and M[6] not in unreached
    r = TestClient(app).get("/calls/schedule", params={"day": DAY.isoformat()}).json()
    assert {u["member"] for u in r["unreached"]} == unreached


def test_a_number_that_cannot_be_rung_ends_its_job(oid):
    day = DAY + timedelta(days=1)
    with SessionLocal() as s:
        assert scheduler.plan_round(s, day) == 10
        s.commit()
        dial = lambda s, job: service.place_call(s, job.flow, job.member_id, job.order_id, job.day, job.ref_id)  # noqa: E731
        handled = scheduler.run_due(s, at(19, day=day), dial, members={M[7]})
        assert len(handled) == 1 and handled[0].status == "skipped" and "ALLOWED" in handled[0].note
        assert scheduler.run_due(s, at(19, 30, day=day), dial, members={M[7]}) == []  # not retried
        late = scheduler.run_due(s, at(21, 5, day=day), members={M[8]})
        assert late[0].note == "too late in the evening"


def test_no_checkin_calls_once_she_has_handed_in(oid):
    day = DAY + timedelta(days=3)
    c = TestClient(app)
    c.post(f"/orders/{oid}/handovers", json={"member_id": M[10], "handed_in": 50, "passed": 50, "leader": M[1]})
    with SessionLocal() as s:
        assert scheduler.plan_round(s, day) == 9
        assert not _jobs(s, M[10], day)


def test_a_manual_call_is_never_retried(oid):
    with SessionLocal() as s:
        call, _ = calls.start_call(s, "checkin", M[9], oid, DAY + timedelta(days=2))
        s.commit()
        before = s.scalar(select(CallJob.id).order_by(CallJob.id.desc()))
        assert scheduler.call_ended(s, call, at(19, 30)) is None
        assert s.scalar(select(CallJob.id).order_by(CallJob.id.desc())) == before
