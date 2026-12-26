"""What a leader should be told about her members without having to look (L-07).

Worked out from the log for one order, group and day: an absence a member reported herself, a member
falling behind (or catching up after she was told), and a member the evening round could not reach.
An item is told once: the leader.told event records what she heard, on the morning call or on the
dashboard, and pending() leaves those out. The leader herself is never in her own list.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Delivery, Event, Group, Member, Order
from .production import last_work_day, progress_report
from .services import WorkflowError, record

BEHIND_STEP = 5  # pieces: told when first this far behind, then again each time it grows by this much


def _events(s: Session, kind: str, order_id: int) -> list[tuple[int, dict]]:
    q = select(Event.seq, Event.payload).where(Event.kind == kind, Event.payload["order"].as_integer() == order_id)
    return list(s.execute(q.order_by(Event.seq)).all())


def _told(s: Session, o: Order, group_id: str) -> tuple[set[str], dict[str, int]]:
    """Keys already told, and the shortfall each member was last told at (0 once she caught up)."""
    keys, last = set(), {}
    for _, p in _events(s, "leader.told", o.id):
        if p.get("group") != group_id:
            continue
        for it in p["items"]:
            keys.add(it["key"])
            if it["kind"] in ("behind", "caught_up"):
                last[it["member"]] = it.get("short", 0)
    return keys, last


def pending(s: Session, o: Order, group_id: str, day: date) -> list[dict]:
    """What the leader hasn't been told yet about `day`: absences still running, who is behind or has
    caught up, and who the round couldn't reach that evening. Empty before production or once the
    group has delivered."""
    g = s.get(Group, group_id)
    if g is None:
        raise WorkflowError("unknown group")
    if o.cancelled_at is not None or o.started_on is None or not o.started_on <= day <= last_work_day(o):
        return []
    if s.scalar(select(Delivery.id).where(Delivery.order_id == o.id, Delivery.group_id == group_id)):
        return []
    names = {m.id: m.name for m in g.members if m.id != g.leader_id}
    keys, last = _told(s, o, group_id)
    items = []
    for seq, p in _events(s, "absence", o.id):
        start = date.fromisoformat(p["start"])
        if p["member"] in names and p["actor"] != g.leader_id and (start - day).days + p["days"] > 0 \
                and f"absence:{seq}" not in keys:
            items.append({"kind": "away", "key": f"absence:{seq}", "member": p["member"], "name": names[p["member"]],
                          "start": p["start"], "days": p["days"], "reason": p["reason"]})
    for r in progress_report(s, o, day):
        m, short, was = r["member"], r["short"], last.get(r["member"], 0)
        if m not in names:
            continue
        if short >= was + BEHIND_STEP:
            items.append({"kind": "behind", "key": f"behind:{m}:{short}", "member": m, "name": names[m],
                          "short": short})
        elif was and short == 0:
            items.append({"kind": "caught_up", "key": f"caught_up:{m}:{day}", "member": m, "name": names[m],
                          "short": 0})
    for _, p in _events(s, "call.gave_up", o.id):
        m = p["member"]
        if p["flow"] in ("checkin", "accept", "offer") and p["day"] == day.isoformat() and m in names \
                and f"unreached:{m}:{day}" not in keys:
            items.append({"kind": "unreached", "key": f"unreached:{m}:{day}", "member": m, "name": names[m],
                          "day": p["day"]})
    return items


def told(s: Session, o: Order, group_id: str, day: date, items: list[dict], via: str) -> None:
    """She has heard these. The reason for an absence is never repeated into this record."""
    if not items:
        return
    keep = ("kind", "key", "member", "short", "days")
    record(s, "leader.told", s.get(Group, group_id).leader_id, {
        "order": o.id, "group": group_id, "day": day.isoformat(), "via": via,
        "items": [{k: it[k] for k in keep if k in it} for it in items]})


def spoken(items: list[dict]) -> list[dict]:
    """What the morning call needs: names and numbers, never the reason for an absence (whoever
    answers her phone hears it)."""
    return [{k: it[k] for k in ("kind", "key", "member", "name", "short", "days") if k in it} for it in items]


def leader_of(s: Session, member_id: str) -> Group | None:
    m = s.get(Member, member_id)
    return m.group if m is not None and m.group.leader_id == member_id else None
