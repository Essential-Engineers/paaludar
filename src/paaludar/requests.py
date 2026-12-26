"""A buyer asks a federation for an order, and the two agree what it is before it becomes one.

The public form creates a request, never an order. The office bearer phones the buyer, then sends
terms (one version of the order sheet). The buyer agrees to exactly one version on their private page.
Once the federation records the deposit in its own account, one order is created and the usual flow
starts. Paaludar never holds or moves the money.

Contact details stay in buyer_requests: the event log gets ids, counts and who acted.
"""

import hashlib
import re
import secrets
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from . import buyer_view, disbursements, onboarding, services, trades, workload
from .core.money import BP
from .core.schedule import IST
from .db import settings
from .models import BuyerRequest, Federation, Group, Member, Offer, Order, OrderStatus, RequestStatus, Switch
from .services import WorkflowError, record

FORM = "buyer_requests"  # the switch for the public form
OPEN = (RequestStatus.NEW, RequestStatus.OFFERED, RequestStatus.AGREED)
KINDS = {"company": "Company", "event": "Event, gifting or hotel", "reseller": "Shop or social enterprise that resells",
         "government": "Government, school or college", "ngo": "NGO or trust", "person": "Just me", "other": "Something else"}
STATES = (
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh",
    "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra",
    "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal")
KARNATAKA = (
    "Bagalkote", "Ballari", "Belagavi", "Bengaluru Rural", "Bengaluru Urban", "Bidar", "Chamarajanagara", "Chikkaballapura",
    "Chikkamagaluru", "Chitradurga", "Dakshina Kannada", "Davanagere", "Dharwad", "Gadag", "Hassan", "Haveri", "Kalaburagi",
    "Kodagu", "Kolar", "Koppal", "Mandya", "Mysuru", "Raichur", "Ramanagara", "Shivamogga", "Tumakuru", "Udupi",
    "Uttara Kannada", "Vijayanagara", "Vijayapura", "Yadgir")
ALSO = {"bangalore": "bengaluru urban", "bengaluru": "bengaluru urban", "bangalore urban": "bengaluru urban",
        "bangalore rural": "bengaluru rural", "mysore": "mysuru", "tumkur": "tumakuru", "belgaum": "belagavi",
        "bellary": "ballari", "shimoga": "shivamogga", "gulbarga": "kalaburagi", "bijapur": "vijayapura",
        "bengaluru south": "ramanagara", "ramanagaram": "ramanagara", "hubli": "dharwad", "mangalore": "dakshina kannada"}

PER_PHONE = 2  # open requests one number may have
PER_FEDERATION = 20  # unanswered requests; more go to the admin
SPAM_DAYS = 30  # a number marked as spam can't send
OFFER_DAYS = 7
SLOW_DAYS = 3
KEEP_DAYS = 90
MIN_NOTICE = 7
MAX_PHOTOS = 4
# Days before bulk work can start: deposit, sample, buyer's approval, copies to leaders, transport.
LEAD_DAYS = {"hand": 12, "photo": 7}
TOO_MANY = "You already have requests open. Use your private page to follow them, or wait for an answer."
LINK = re.compile(r"(https?:|www\.|\b[\w-]+\.(com|net|org|in|ru|xyz|info|io|co|link|top|shop)\b)", re.I)
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _line(raw: str | None, what: str, most: int = 120, need: bool = True) -> str | None:
    v = " ".join((raw or "").split())
    if not v and not need:
        return None
    if not v or len(v) > most:
        raise WorkflowError(f"enter {what} (up to {most} characters)")
    if LINK.search(v):
        raise WorkflowError(f"leave web links out of {what}")
    return v


def details_in(raw: dict) -> dict:
    if len(raw) > 12:
        raise WorkflowError("at most 12 details")
    return {k: v for k, v in ((_line(k, "each detail's name", 40), _line(v, "each detail", 200, need=False))
                              for k, v in raw.items()) if v}


# ---- the public form's switch ----

def is_open(s: Session) -> bool:
    row = s.get(Switch, FORM)
    return bool(row and row.on)


def set_open(s: Session, on: bool, actor: str) -> None:
    row = s.get(Switch, FORM)
    if row is None:
        s.add(Switch(name=FORM, on=on))
    else:
        row.on = on
    record(s, "requests.form_opened" if on else "requests.form_closed", actor, {})


# ---- finding a federation ----

def place(raw: str | None) -> str:
    v = " ".join((raw or "").lower().split())
    v = v.removesuffix(next((x for x in (" district", " dist.", " dist") if v.endswith(x)), ""))
    return ALSO.get(v, v)


def _nearness(f: Federation, state: str, district: str) -> int | None:
    if place(f.district) == district and place(f.state) == state:
        return 0
    if any(place(x) == district for x in f.serves or []) and place(f.state) == state:
        return 1
    return 2 if place(f.state) == state else None


def _groups(s: Session, federation_id: str) -> list[Group]:
    return list(s.scalars(select(Group).where(Group.federation_id == federation_id).order_by(Group.name)))


def find(s: Session, state: str, district: str, trade: str) -> list[dict]:
    """Federations that agreed to be listed and do this work, nearest first. Nothing about members."""
    out = []
    for f in s.scalars(select(Federation).where(Federation.listed, ~Federation.paused).order_by(Federation.name)):
        near = _nearness(f, place(state), place(district))
        mine = [g for g in _groups(s, f.id) if services.makers(g, trade)]
        if near is None or not mine:
            continue
        done = s.scalar(select(func.count()).select_from(Order).where(
            Order.federation_id == f.id, Order.status.in_((OrderStatus.DELIVERED, OrderStatus.PAID))))
        out.append({"id": f.id, "name": f.name, "district": f.district, "state": f.state, "near": near, "completed": done,
                    "trades": sorted({t for g in mine for t in onboarding.group_trades(g)}, key=list(trades.TRADES).index),
                    "groups": [{"id": g.id, "name": g.name, "village": g.village} for g in mine]})
    return sorted(out, key=lambda x: (x["near"], x["name"]))


# ---- the buyer sends it ----

def submit(s: Session, x: dict, today: date) -> BuyerRequest:
    """x is the checked form (api/requests.RequestIn). The browser makes the private token, so sending the
    same form twice finds the first request instead of making a second."""
    if not is_open(s):
        raise WorkflowError("new requests are closed at the moment")
    if not TOKEN.match(x["token"]):
        raise WorkflowError("reload the page and try again")
    s.execute(text("SELECT pg_advisory_xact_lock(4243)"))  # the limits below count, so one at a time
    if (old := s.scalars(select(BuyerRequest).where(BuyerRequest.token_hash == _hash(x["token"]))).first()) is not None:
        return old
    phone = onboarding.phone_key(x["phone"])
    if phone[3] not in "6789":
        raise WorkflowError("enter an Indian mobile number, so the federation can call you")
    if x["trade"] not in trades.TRADES:
        raise WorkflowError("choose what kind of work it is")
    if x["kind"] not in KINDS or x["state"] not in STATES or x["sample"] not in LEAD_DAYS:
        raise WorkflowError("choose from the list")
    if x["due"] < today + timedelta(days=MIN_NOTICE):
        raise WorkflowError(f"choose a delivery date at least {MIN_NOTICE} days away")
    if x["due"] > today + timedelta(days=730):
        raise WorkflowError("choose a delivery date within two years")
    row = BuyerRequest(
        token_hash=_hash(x["token"]), phone=phone, contact=_line(x["contact"], "your name", 80),
        organisation=_line(x["organisation"], "your organisation", 100, need=False), email=x["email"] or None,
        place=_line(x["place"], "the delivery place", 200), kind=x["kind"], heard=_line(x["heard"], "how you heard of us", 100, need=False),
        state=x["state"], district=_line(x["district"], "your district", 60), product=_line(x["product"], "what you need", 80),
        trade=x["trade"], details=details_in(x["details"]), quantity=x["quantity"], target_price=x["target_price"], due=x["due"],
        sample=x["sample"], status=RequestStatus.NEW)
    mine = select(BuyerRequest).where(BuyerRequest.phone == phone)
    if s.scalars(mine.where(BuyerRequest.status == RequestStatus.SPAM, BuyerRequest.updated_at > _now() - timedelta(days=SPAM_DAYS))).first():
        raise WorkflowError(TOO_MANY)
    waiting = s.scalars(mine.where(BuyerRequest.status.in_(OPEN))).all()
    if any((r.product.lower(), r.quantity, r.due) == (row.product.lower(), row.quantity, row.due) for r in waiting):
        raise WorkflowError("you have already sent this request")
    if len(waiting) >= PER_PHONE:
        raise WorkflowError(TOO_MANY)
    if x["federation_id"]:
        chosen = next((f for f in find(s, row.state, row.district, row.trade) if f["id"] == x["federation_id"]), None)
        if chosen is None:
            raise WorkflowError("that federation is not taking requests for this; choose another")
        if x["preferred_group"]:
            if x["preferred_group"] not in {g["id"] for g in chosen["groups"]}:
                raise WorkflowError("that group does not do this work; choose another")
            row.preferred_group = x["preferred_group"]
        unanswered = s.scalar(select(func.count()).select_from(BuyerRequest).where(
            BuyerRequest.federation_id == chosen["id"], BuyerRequest.status == RequestStatus.NEW))
        row.federation_id = chosen["id"] if unanswered < PER_FEDERATION else None
    s.add(row)
    s.flush()
    record(s, "request.received", "buyer", {"request": row.id, "federation": row.federation_id, "trade": row.trade,
                                            "quantity": row.quantity, "due": row.due.isoformat()})
    return row


def by_token(s: Session, token: str) -> BuyerRequest | None:
    if not TOKEN.match(token or ""):
        return None
    return s.scalars(select(BuyerRequest).where(BuyerRequest.token_hash == _hash(token))).first()


def _lock(s: Session, r: BuyerRequest, *allowed: RequestStatus) -> None:
    s.refresh(r, with_for_update=True)
    s.expire(r, ["offers"])
    if r.status not in allowed:
        raise WorkflowError(f"this request is already {r.status}; reload the page")


def _set(s: Session, r: BuyerRequest, status: RequestStatus) -> None:
    r.status, r.updated_at = status, _now()


# ---- the federation answers ----

def check(s: Session, r: BuyerRequest, today: date) -> dict | None:
    """What each group could make by the date, after the work it already has and the days the deposit,
    sample and transport take. An estimate for the office bearer; the split works it out again."""
    if r.federation_id is None:
        return None
    window = max((r.due - today).days - services.PACKING_DAYS, 0)
    days = max(window - LEAD_DAYS[r.sample], 0)
    busy = workload.busy(s, r.federation_id, today)
    rows = []
    for g in _groups(s, r.federation_id):
        able = services.makers(g, r.trade)
        # This order's days alone, and never more than the whole time until then leaves after other work
        # (which the group can get on with while the sample is being settled).
        pieces = min(services.group_cap(g, days, r.trade), services.group_cap(g, window, r.trade, busy)) if able else 0
        rows.append({"id": g.id, "name": g.name, "village": g.village, "members": len(able), "pieces": pieces,
                     "orders": sorted(busy.orders.get(g.id, []))})
    others = s.execute(select(func.count(), func.coalesce(func.sum(BuyerRequest.quantity), 0)).where(
        BuyerRequest.federation_id == r.federation_id, BuyerRequest.id != r.id,
        BuyerRequest.status.in_((RequestStatus.OFFERED, RequestStatus.AGREED)))).one()
    total = sum(x["pieces"] for x in rows)
    rates = sorted(services.member_rate(m) for g in _groups(s, r.federation_id) for m in services.makers(g, r.trade))
    return {"days": days, "lead_days": LEAD_DAYS[r.sample], "groups": rows, "total": total, "enough": total >= r.quantity,
            "pieces_a_day": rates[len(rates) // 2] if rates else None,
            "others": {"requests": others[0], "pieces": int(others[1])}}


def called(s: Session, r: BuyerRequest, note: str, actor: str) -> None:
    _lock(s, r, RequestStatus.NEW, RequestStatus.OFFERED)
    r.called_at, r.called_by, r.call_note = _now(), actor, _line(note, "what you agreed on the call", 1000)
    record(s, "request.called", actor, {"request": r.id})


def decline(s: Session, r: BuyerRequest, reason: str, actor: str) -> None:
    _lock(s, r, RequestStatus.NEW, RequestStatus.OFFERED, RequestStatus.AGREED)
    r.reason = _line(reason, "the reason", 300)
    _set(s, r, RequestStatus.DECLINED)
    record(s, "request.declined", actor, {"request": r.id})


def spam(s: Session, r: BuyerRequest, actor: str) -> None:
    _lock(s, r, RequestStatus.NEW)
    _set(s, r, RequestStatus.SPAM)
    record(s, "request.spam", actor, {"request": r.id})


def assign(s: Session, r: BuyerRequest, federation_id: str, actor: str) -> None:
    """The admin passes on a request no federation has."""
    _lock(s, r, RequestStatus.NEW)
    if r.federation_id is not None:
        raise WorkflowError("a federation already has this request")
    if s.get(Federation, federation_id) is None:
        raise WorkflowError("unknown federation")
    r.federation_id = federation_id
    record(s, "request.assigned", actor, {"request": r.id, "federation": federation_id})


def offer(s: Session, r: BuyerRequest, sheet: dict, material: int, overhead: int, wage: int, actor: str, today: date) -> Offer:
    """A new version of the terms. Allowed again until the deposit arrives; the buyer must then agree again."""
    _lock(s, r, RequestStatus.NEW, RequestStatus.OFFERED, RequestStatus.AGREED)
    if r.called_at is None:
        raise WorkflowError("phone the buyer first and record the call")
    if sheet["due"] <= today.isoformat():
        raise WorkflowError("choose a delivery date in the future")
    sheet = sheet | {"product": _line(sheet["product"], "the product", 80), "details": details_in(sheet["details"]),
                     "must": [_line(x, "each must-have", 200) for x in sheet["must"] if x.strip()],
                     "reject": [_line(x, "each reason to reject", 200) for x in sheet["reject"] if x.strip()],
                     "open": [_line(x, "each open question", 200) for x in sheet["open"] if x.strip()]}
    total = sheet["quantity"] * sheet["price"]
    sheet |= {"total": total, "deposit": -(-total * sheet["deposit_bp"] // BP)}
    o = Offer(request_id=r.id, version=max((x.version for x in r.offers), default=0) + 1, sheet=sheet,
              material_per_piece=material, overhead_total=overhead, daily_wage=wage, created_by=actor,
              expires_at=_now() + timedelta(days=OFFER_DAYS))
    s.add(o)
    _set(s, r, RequestStatus.OFFERED)
    record(s, "request.offered", actor, {"request": r.id, "version": o.version, "quantity": sheet["quantity"],
                                         "price": sheet["price"], "due": sheet["due"], "deposit": sheet["deposit"]})
    s.flush()
    s.expire(r, ["offers"])
    return o


def agree(s: Session, r: BuyerRequest, version: int) -> None:
    _lock(s, r, RequestStatus.OFFERED)
    o = r.offers[-1]
    if o.version != version:
        raise WorkflowError("the federation has changed the terms; reload the page to read them")
    if o.expires_at <= _now():
        raise WorkflowError("these terms have expired; ask the federation to send them again")
    if o.sheet["open"]:
        raise WorkflowError("some questions are still open; settle them with the federation first")
    o.agreed_at = _now()
    _set(s, r, RequestStatus.AGREED)
    record(s, "request.agreed", "buyer", {"request": r.id, "version": version})


def cancel(s: Session, r: BuyerRequest) -> None:
    _lock(s, r, *OPEN)
    _set(s, r, RequestStatus.CANCELLED)
    record(s, "request.cancelled", "buyer", {"request": r.id})


def add_photo(s: Session, r: BuyerRequest, path: str) -> None:
    _lock(s, r, *OPEN)
    if r.called_at is None:
        raise WorkflowError("you can add photos after the federation has phoned you")
    if len(r.photos or []) >= MAX_PHOTOS:
        raise WorkflowError(f"at most {MAX_PHOTOS} photos")
    r.photos = [*(r.photos or []), path]
    record(s, "request.photo", "buyer", {"request": r.id, "count": len(r.photos)})


def confirm(s: Session, r: BuyerRequest, amount: int, ref: str, day: date, actor: str) -> Order:
    """The deposit is in the federation's account, or none was asked for: the one moment a request becomes an order."""
    from . import inspection

    _lock(s, r, RequestStatus.AGREED)
    o = r.offers[-1]
    sheet = o.sheet
    if amount < sheet["deposit"]:
        raise WorkflowError("that is less than the agreed deposit")
    order = Order(federation_id=r.federation_id, buyer=r.organisation or r.contact, product=sheet["product"], trade=r.trade,
                  spec=sheet["details"], quantity=sheet["quantity"], price_per_piece=sheet["price"],
                  material_per_piece=o.material_per_piece, overhead_total=o.overhead_total, due=date.fromisoformat(sheet["due"]), checked=inspection.FOR_NEW_ORDERS)
    s.add(order)
    s.flush()
    record(s, "order.created", actor, {"order": order.id, "request": r.id, "federation_id": r.federation_id, "buyer": order.buyer,
                                       "product": order.product, "trade": order.trade, "quantity": order.quantity,
                                       "price_per_piece": order.price_per_piece, "due": sheet["due"]})
    services.quote(s, order, o.daily_wage, 1000)
    if amount or sheet["deposit"]:
        disbursements.record_buyer_payment(s, order, actor, amount, ref, day)
    r.order_id = order.id
    _set(s, r, RequestStatus.ORDERED)
    record(s, "request.ordered", actor, {"request": r.id, "order": order.id})
    return order


def new_link(s: Session, r: BuyerRequest, actor: str) -> str:
    """For a buyer who lost their page. The old link stops working."""
    _lock(s, r, *OPEN, RequestStatus.ORDERED)
    token = secrets.token_urlsafe(32)
    r.token_hash = _hash(token)
    record(s, "request.link_replaced", actor, {"request": r.id})
    return token


def share_link(s: Session, r: BuyerRequest) -> str:
    """The read-only tracking link, for the buyer to pass on. Unlike their own page it can change nothing."""
    if r.order_id is None:
        raise WorkflowError("the tracking link comes once the order is confirmed")
    order = s.get(Order, r.order_id)
    live = [x for x in buyer_view.links(s, order) if x["active"] and x["created_by"] == "buyer"]
    if len(live) >= 5:
        raise WorkflowError("you have made five links already; ask the federation to switch one off")
    return buyer_view.create(s, order, "buyer")[1]


def tidy(s: Session) -> int:
    """Remove contact details and photos of requests that ended, or were never answered, KEEP_DAYS ago."""
    from pathlib import Path

    old = s.scalars(select(BuyerRequest).where(
        BuyerRequest.phone.is_not(None), BuyerRequest.updated_at < _now() - timedelta(days=KEEP_DAYS),
        or_(BuyerRequest.status.in_((RequestStatus.DECLINED, RequestStatus.CANCELLED, RequestStatus.SPAM)),
            BuyerRequest.status.in_(OPEN))).with_for_update(skip_locked=True)).all()
    for r in old:
        for p in r.photos or []:
            Path(p).unlink(missing_ok=True)
        r.contact = r.organisation = r.phone = r.email = r.place = r.call_note = None
        r.photos = []
        if r.status in OPEN:
            r.status = RequestStatus.CANCELLED
        record(s, "request.details_removed", "system", {"request": r.id})
    return len(old)


# ---- what each side sees ----

def _offer_out(o: Offer) -> dict:
    return {"version": o.version, "sheet": o.sheet, "created_at": o.created_at, "expires_at": o.expires_at,
            "expired": o.agreed_at is None and o.expires_at <= _now(), "agreed_at": o.agreed_at}


def _asked(r: BuyerRequest) -> dict:
    return {"id": r.id, "status": r.status, "product": r.product, "trade": r.trade, "trade_label": trades.label(r.trade),
            "quantity": r.quantity, "target_price": r.target_price, "due": r.due, "details": r.details, "state": r.state,
            "district": r.district, "place": r.place, "sample": r.sample, "created_at": r.created_at, "called": r.called_at is not None,
            "reason": r.reason, "photos": len(r.photos or []), "order_id": r.order_id}


def buyer_out(s: Session, r: BuyerRequest) -> dict:
    """The buyer's own page. Never the federation's costs, call notes, groups' capacity or members."""
    from . import briefing, inspection

    fed = s.get(Federation, r.federation_id) if r.federation_id else None
    out = _asked(r) | {"federation": {"name": fed.name, "district": fed.district} if fed else None,
                       "preferred": s.get(Group, r.preferred_group).name if r.preferred_group else None,
                       "offer": _offer_out(r.offers[-1]) if r.offers else None, "samples": [], "stage": None,
                       "simulated": settings.paaludar_demo}
    if r.order_id:
        order = s.get(Order, r.order_id)
        out["stage"], out["cancelled"] = buyer_view.stage(s, order), buyer_view.cancelled(s, order)
        if order.status == OrderStatus.SPLIT_APPROVED:
            out["extra_ask"], out["samples_allowed"] = order.extra_ask, briefing.allowed(s, order)
        out["samples"] = [{"round": x.round, "by_hand": x.by_hand, "note": x.note, "sent_at": x.sent_at,
                           "approved": x.approved, "answer": x.answer} for x in briefing.rounds(s, order)]
        out["can_report"], out["reports"] = inspection.can_report(s, order, datetime.now(IST).date()), inspection.reports_out(s, order)
        if order.status == OrderStatus.SPLIT_APPROVED:
            last = out["samples"][-1] if out["samples"] else None
            out["stage"] = ("Groups chosen, sample comes next" if last is None else "Your sample to check" if last["approved"] is None
                            else "Sample approved, groups getting ready" if last["approved"] else "Sample being changed")
    return out


def federation_out(s: Session, r: BuyerRequest) -> dict:
    age = _now() - r.created_at
    return _asked(r) | {
        "federation_id": r.federation_id, "contact": r.contact, "organisation": r.organisation, "phone": r.phone, "email": r.email,
        "kind": KINDS.get(r.kind, r.kind), "heard": r.heard, "preferred": s.get(Group, r.preferred_group).name if r.preferred_group else None,
        "called_at": r.called_at, "call_note": r.call_note, "slow": r.status == RequestStatus.NEW and age > timedelta(days=SLOW_DAYS),
        "offers": [_offer_out(o) | {"material": o.material_per_piece, "overhead": o.overhead_total, "wage": o.daily_wage} for o in r.offers]}


def rows(s: Session, federation_id: str | None, everything: bool) -> list[BuyerRequest]:
    q = select(BuyerRequest).where(BuyerRequest.status != RequestStatus.SPAM).order_by(BuyerRequest.id.desc()).limit(200)
    return list(s.scalars(q if everything else q.where(BuyerRequest.federation_id == federation_id)))


# ---- federations, by the platform admin ----

def add_federation(s: Session, fid: str, name: str, state: str, district: str, serves: list[str], actor: str) -> Federation:
    fid = onboarding.lokos_id(fid, "federation's")
    if s.get(Federation, fid) is not None:
        raise WorkflowError(f"federation {fid} is already in Paaludar")
    f = Federation(id=fid, name=_line(name, "the federation's name", 100))
    _where(f, state, district, serves)
    s.add(f)
    s.flush()
    record(s, "federation.added", actor, {"federation": f.id, "name": f.name, "state": f.state, "district": f.district})
    return f


def _where(f: Federation, state: str, district: str, serves: list[str]) -> None:
    if state not in STATES:
        raise WorkflowError("choose a state")
    f.state, f.district = state, _line(district, "the district", 60)
    f.serves = sorted({_line(x, "each district", 60) for x in serves if x.strip()})


def set_listing(s: Session, f: Federation, listed: bool, state: str, district: str, serves: list[str], actor: str) -> None:
    _where(f, state, district, serves)
    f.listed = listed
    record(s, "federation.listing", actor, {"federation": f.id, "listed": listed, "district": f.district, "serves": f.serves})


def pause(s: Session, f: Federation, paused: bool, actor: str) -> None:
    f.paused = paused
    record(s, "federation.paused" if paused else "federation.resumed", actor, {"federation": f.id})


def federation_row(s: Session, f: Federation) -> dict:
    members = s.scalar(select(func.count()).select_from(Member).join(Group).where(Group.federation_id == f.id))
    return {"id": f.id, "name": f.name, "state": f.state, "district": f.district, "serves": f.serves or [], "listed": f.listed,
            "paused": f.paused, "groups": len(_groups(s, f.id)), "members": members}
