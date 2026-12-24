"""What the buyer's tracking page says about the date: a warning only when there is something to warn about."""

from datetime import timedelta

from sqlalchemy import select
from test_demo_journey import _demo_setup

from paaludar import buyer_view
from paaludar.db import SessionLocal
from paaludar.models import Assignment, AssignmentStatus, CheckIn, Member, Order


def test_the_buyer_is_warned_only_when_pieces_may_really_be_late():
    oid = _demo_setup().build("production")  # everyone said yes; a tenth is held back
    with SessionLocal() as s:
        o = s.get(Order, oid)
        day = o.started_on

        def says(when=day):
            s.flush()
            p = buyer_view.view(s, o, when)["progress"]
            assert (p["short"] is not None) == (p["forecast"] == "late")
            return p["forecast"]
        assert o.reserve and says() == "time_left"

        # Most of one group hasn't answered yet: nobody is late, so no warning.
        mine = s.scalars(select(Assignment).join(Member).where(Assignment.order_id == oid, Member.group_id == "SIM-SHG-03")).all()
        agreed = {a.id: a.accepted for a in mine}
        for a in mine[1:]:
            a.accepted, a.status = None, AssignmentStatus.PROPOSED
        assert says() == "agreeing"
        # Near the due date with little made, there is no time left, whoever has answered.
        assert says(o.due - timedelta(days=3)) == "late"
        assert says(o.due) == "late"

        for a in mine:
            a.accepted, a.status = agreed[a.id], AssignmentStatus.ACCEPTED
        # A member far behind her own pace is a warning even while others have room.
        for d in range(8):
            s.add(CheckIn(order_id=oid, member_id=mine[0].member_id, day=day + timedelta(days=d), made=0))
        assert says(day + timedelta(days=12)) == "late"

        s.rollback()
        o = s.get(Order, oid)
        o.quantity = sum(gs.proposed for gs in o.shares)  # nothing held back
        assert says() == "on_track"
