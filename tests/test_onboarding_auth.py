"""Who may add SHGs and members, through the real sign-in checks: the federation's office bearer adds
an SHG with its leader; only a group's own leader adds its members."""

import pytest
from test_auth import LEAD1, OB, VIEWER, signin

from paaludar.db import SessionLocal
from paaludar.models import Federation
from paaludar.seed import seed

MEMBER = {"name": "Sakamma", "phone": "9845022222", "language": "kn", "trades": ["tailoring"],
          "declared_rate": 18, "consent": True}
GROUP = {"federation_id": "SIM-CLF-01", "id": "KN-MND-0451", "name": "Sri Gowri SHG", "village": "Keragodu",
         "leader": MEMBER | {"id": "KN-MND-0451-M01", "name": "Gowramma K", "phone": "9845011111"},
         "leader_password": "gowri-temp-1"}


@pytest.fixture(scope="module")
def seeded(real_auth):
    seed()
    with SessionLocal.begin() as s:
        s.add(Federation(id="SIM-CLF-02", name="Another federation (simulated)"))


def test_the_office_bearer_adds_an_shg_and_its_leader_can_sign_in(seeded):
    ob = signin(OB)
    assert ob.post("/groups", json=GROUP | {"federation_id": "SIM-CLF-02", "id": "KN-X-1",
                                             "leader": GROUP["leader"] | {"id": "KN-X-1-M01"}}).status_code == 403
    assert signin(LEAD1).post("/groups", json=GROUP).status_code == 403
    assert signin(VIEWER).post("/groups", json=GROUP).status_code == 403
    r = ob.post("/groups", json=GROUP)
    assert r.status_code == 200, r.text
    lead = signin("+919845011111", "gowri-temp-1")
    me = lead.get("/auth/me").json()
    assert me["user"]["must_change_password"] and me["user"]["member_id"] == "KN-MND-0451-M01"


def test_only_her_own_leader_adds_a_member(seeded):
    assert signin(LEAD1).post("/groups/SIM-SHG-02/members", json=MEMBER | {"id": "SIM-SHG-02-M11"}).status_code == 403
    assert signin(OB).post("/groups/SIM-SHG-01/members", json=MEMBER | {"id": "SIM-SHG-01-M11"}).status_code == 403
    r = signin(LEAD1).post("/groups/SIM-SHG-01/members", json=MEMBER | {"id": "SIM-SHG-01-M11"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"


def test_who_sees_a_groups_members(seeded):
    assert signin(LEAD1).get("/groups/SIM-SHG-02/members").status_code == 403
    assert signin(LEAD1).get("/groups/SIM-SHG-01/members").status_code == 200
    for who in (OB, VIEWER):
        v = signin(who).get("/groups/SIM-SHG-05/members").json()
        assert all(m["phone"].startswith("ending ") for m in v["members"])  # never the whole number
