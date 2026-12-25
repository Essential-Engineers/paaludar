"""The public request form, the buyer's private page, and the federation's side of both (requests.py, briefing.py).

The buyer's token is made in their browser, sent only in request bodies and stored as a hash."""

import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import deque
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import briefing, inspection, onboarding, requests, trades
from ..core import password
from ..core.schedule import IST
from ..db import get_session, settings
from ..models import BuyerRequest, Federation, Group, Order, Role, User
from ..services import WorkflowError, record
from .access import Me, act, need
from .uploads import save_upload, serve_photo

router = APIRouter(tags=["buyer requests"])
page_router = APIRouter(include_in_schema=False)
DB = Annotated[Session, Depends(get_session)]
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow", "X-Frame-Options": "DENY"}
Short = Annotated[str, Field(max_length=300)]


def _today() -> date:
    return datetime.now(IST).date()


def _run(s: Session, fn, *args):
    try:
        out = fn(s, *args)
        s.commit()
        return out
    except WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))


def _private(x) -> JSONResponse:
    return JSONResponse(jsonable_encoder(x), headers=PRIVATE)


# ---- limits per connection, in memory: they clear on a restart and are never written down ----

SALT = secrets.token_bytes(16)
_seen: dict[str, deque] = {}


def limit(req: Request, what: str, most: int, seconds: int) -> None:
    host = req.client.host if req.client else ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return
    if ip.is_private or ip.is_loopback:
        return  # the proxy did not pass on the visitor's address: one limit for everybody would shut the form
    if ip.version == 6:
        ip = ipaddress.ip_network(f"{ip}/64", strict=False).network_address
    now = time.monotonic()
    if len(_seen) > 20_000:
        for k in [k for k, q in _seen.items() if not q or now - q[-1] > 86_400]:
            del _seen[k]
    q = _seen.setdefault(what + hmac.new(SALT, str(ip).encode(), hashlib.sha256).hexdigest(), deque())
    while q and now - q[0] > seconds:
        q.popleft()
    if len(q) >= most:
        raise HTTPException(429, "Too many tries from this connection. Wait a while, then try again.")
    q.append(now)


# ---- public: the form ----

@page_router.get("/request", response_class=HTMLResponse)
def request_page():
    """The form, or with '#token' the buyer's private page. The browser never sends the '#' part."""
    return HTMLResponse((Path(__file__).parent.parent / "web" / "request.html").read_text(), headers=PRIVATE)


@router.get("/request/form")
def request_form(s: DB):
    return {"open": requests.is_open(s), "states": requests.STATES, "districts": {"Karnataka": requests.KARNATAKA},
            "kinds": requests.KINDS, "trades": trades.TRADES, "today": _today(), "min_notice": requests.MIN_NOTICE}


class FindIn(BaseModel):
    state: Short
    district: Short
    trade: Short


@router.post("/request/find")
def request_find(body: FindIn, req: Request, s: DB):
    limit(req, "find", 120, 3600)
    return requests.find(s, body.state, body.district, body.trade) if requests.is_open(s) else []


class RequestIn(BaseModel):
    token: Short
    federation_id: Short | None = None
    preferred_group: Short | None = None
    contact: Short
    organisation: Short | None = None
    phone: Short
    email: str | None = Field(None, max_length=120, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    place: Short
    kind: Short
    heard: Short | None = None
    state: Short
    district: Short
    product: Short
    trade: Short
    details: dict[str, Short] = {}
    quantity: int = Field(gt=0, le=1_000_000)
    target_price: int | None = Field(None, gt=0, le=100_000_00, description="paise a piece")
    due: date
    sample: Literal["hand", "photo"] = "hand"
    consent: Literal[True]
    website: str = Field("", max_length=300, description="hidden on the page: only a bot fills it in")
    seconds: int = Field(description="how long the form was open")


@router.post("/request/send")
def request_send(body: RequestIn, req: Request, s: DB):
    if body.website:
        return _private({"ok": True})  # a bot learns nothing; nothing is kept
    if body.seconds < 3:  # the page waits this long by itself; a person must never think a dropped form was sent
        raise HTTPException(409, "That was very quick. Check the form and press Send again.")
    limit(req, "send", 10, 86_400)
    requests.tidy(s)
    r = _run(s, requests.submit, body.model_dump(exclude={"consent", "website", "seconds"}), _today())
    return _private({"ok": True, "with_federation": r.federation_id is not None})


# ---- public: the buyer's private page ----

class TokenIn(BaseModel):
    token: Short


def _mine(s: Session, req: Request, token: str) -> BuyerRequest:
    r = requests.by_token(s, token)
    if r is None:
        limit(req, "guess", 30, 3600)
        raise HTTPException(404, "This page is not active. Ask the federation for a new link.")
    return r


@router.post("/request/view")
def request_view(body: TokenIn, req: Request, s: DB):
    return _private(requests.buyer_out(s, _mine(s, req, body.token)))


class AgreeIn(TokenIn):
    version: int


@router.post("/request/agree")
def request_agree(body: AgreeIn, req: Request, s: DB):
    r = _mine(s, req, body.token)
    _run(s, requests.agree, r, body.version)
    return _private(requests.buyer_out(s, r))


@router.post("/request/cancel")
def request_cancel(body: TokenIn, req: Request, s: DB):
    r = _mine(s, req, body.token)
    _run(s, requests.cancel, r)
    return _private(requests.buyer_out(s, r))


@router.post("/request/photo")
def request_add_photo(req: Request, s: DB, token: Annotated[str, Form(max_length=300)], photo: UploadFile = File()):
    r = _mine(s, req, token)
    limit(req, "photo", 20, 3600)
    if r.called_at is None or r.status not in requests.OPEN or len(r.photos or []) >= requests.MAX_PHOTOS:
        raise HTTPException(409, f"You can add up to {requests.MAX_PHOTOS} photos after the federation has phoned you.")
    path = save_upload(f"request-{r.id}", photo)
    try:
        _run(s, requests.add_photo, r, path)
    except HTTPException:
        Path(path).unlink(missing_ok=True)
        raise
    return _private(requests.buyer_out(s, r))


class PhotoIn(TokenIn):
    photo: int | None = None  # one of the buyer's own
    round: int | None = None  # or a sample's
    report: int | None = None  # or the one sent with a report


@router.post("/request/see-photo")
def request_see_photo(body: PhotoIn, req: Request, s: DB):
    r = _mine(s, req, body.token)
    if body.round is not None and r.order_id:
        return _round_photo(s, s.get(Order, r.order_id), body.round)
    if body.report is not None and r.order_id:
        return _report_photo(s, s.get(Order, r.order_id), body.report)
    return _own_photo(r, body.photo)


def _own_photo(r: BuyerRequest, i: int | None):
    photos = r.photos or []
    return serve_photo(photos[i] if i is not None and 0 <= i < len(photos) else None)


def _round_photo(s: Session, o: Order, round_: int):
    return serve_photo(next((x.photo for x in briefing.rounds(s, o) if x.round == round_), None))


def _report_photo(s: Session, o: Order, report_id: int):
    return serve_photo(next((x.photo for x in inspection.reports(s, o) if x.id == report_id), None))


@router.post("/request/report")
def request_report(req: Request, s: DB, token: Annotated[str, Form(max_length=300)], pieces: Annotated[int, Form(ge=1, le=1_000_000)],
                   reason: Annotated[str, Form(max_length=300)], label: Annotated[str | None, Form(max_length=60)] = None,
                   photo: UploadFile | None = File(None)):
    """The buyer reports a fault, with a photo if they have one. It changes no count and no money."""
    r = _mine(s, req, token)
    limit(req, "report", 20, 3600)
    if r.order_id is None:
        raise HTTPException(409, "there is no order yet")
    o = s.get(Order, r.order_id)
    if not inspection.can_report(s, o, _today()):
        raise HTTPException(409, "Problems can be reported once pieces have been sent, for the days agreed in your terms. After that, call the federation.")
    path = save_upload(f"report-{o.id}", photo) if photo is not None and photo.filename else None
    try:
        _run(s, inspection.report, o, pieces, reason, label, path, _today())
    except HTTPException:
        if path:
            Path(path).unlink(missing_ok=True)
        raise
    return _private(requests.buyer_out(s, r))


class SampleIn(TokenIn):
    round: int
    ok: bool
    change: Annotated[str, Field(max_length=500)] | None = None


@router.post("/request/sample")
def request_sample(body: SampleIn, req: Request, s: DB):
    r = _mine(s, req, body.token)
    if r.order_id is None:
        raise HTTPException(409, "there is no sample yet")
    _run(s, briefing.answer_sample, s.get(Order, r.order_id), body.round, body.ok, body.change)
    return _private(requests.buyer_out(s, r))


@router.post("/request/extra-sample")
def request_extra_sample(body: TokenIn, req: Request, s: DB):
    r = _mine(s, req, body.token)
    if r.order_id is None:
        raise HTTPException(409, "there is no sample yet")
    _run(s, briefing.agree_extra, s.get(Order, r.order_id))
    return _private(requests.buyer_out(s, r))


@router.post("/request/share")
def request_share(body: TokenIn, req: Request, s: DB):
    return _private({"path": f"/track#{_run(s, requests.share_link, _mine(s, req, body.token))}"})


# ---- the federation, and the platform admin for requests no federation has ----

def _request(s: Session, p: Me, request_id: int) -> BuyerRequest:
    r = s.get(BuyerRequest, request_id)
    if r is None:
        raise HTTPException(404, "request not found")
    need(p.everywhere or (r.federation_id is not None and p.sees_federation(r.federation_id)), "that request is not your federation's")
    return r


@router.get("/requests")
def list_requests(p: Me, s: DB):
    if requests.tidy(s):
        s.commit()
    return {"open": requests.is_open(s), "simulated": settings.paaludar_demo, "requests": [requests.federation_out(s, r) for r in requests.rows(s, p.federation_id, p.everywhere)]}


@router.get("/requests/{request_id}")
def read_request(request_id: int, p: Me, s: DB):
    r = _request(s, p, request_id)
    return requests.federation_out(s, r) | {"check": requests.check(s, r, _today()) if r.status in requests.OPEN else None}


@router.get("/requests/{request_id}/photos/{index}", include_in_schema=False)
def request_photo(request_id: int, index: int, p: Me, s: DB):
    return _own_photo(_request(s, p, request_id), index)


class Note(BaseModel):
    text: str = Field(max_length=1000)
    actor: str | None = None


@router.post("/requests/{request_id}/call")
def call_request(request_id: int, body: Note, p: Me, s: DB):
    r = _request(s, p, request_id)
    _run(s, requests.called, r, body.text, act(p, body.actor))
    return requests.federation_out(s, r)


@router.post("/requests/{request_id}/decline")
def decline_request(request_id: int, body: Note, p: Me, s: DB):
    r = _request(s, p, request_id)
    _run(s, requests.decline, r, body.text, act(p, body.actor))
    return requests.federation_out(s, r)


@router.post("/requests/{request_id}/spam")
def spam_request(request_id: int, p: Me, s: DB):
    _run(s, requests.spam, _request(s, p, request_id), act(p))
    return {"id": request_id, "status": "spam"}


class AssignIn(BaseModel):
    federation_id: str


@router.post("/requests/{request_id}/assign")
def assign_request(request_id: int, body: AssignIn, p: Me, s: DB):
    r = _request(s, p, request_id)
    _run(s, requests.assign, r, body.federation_id, act(p))
    return requests.federation_out(s, r)


class SheetIn(BaseModel):
    """What the buyer agrees to, word for word."""
    product: Short
    quantity: int = Field(gt=0, le=1_000_000)
    price: int = Field(gt=0, le=100_000_00, description="paise a piece")
    due: date
    details: dict[str, Short] = {}
    must: list[Short] = Field([], max_length=10)
    reject: list[Short] = Field([], max_length=10)
    open: list[Short] = Field([], max_length=10, description="questions still to settle; the buyer can't agree while any is left")
    deposit_bp: int = Field(4000, ge=0, le=10_000)
    balance_days: int = Field(7, ge=0, le=90)
    transport: Literal["included", "buyer"] = "included"
    samples: Literal["included", "buyer"] = "included"
    sample_rounds: int = Field(2, ge=1, le=5)
    defect_days: int = Field(7, ge=1, le=60)
    tax: Short = ""
    help: Short = ""  # who to call about a problem


class OfferIn(BaseModel):
    sheet: SheetIn
    material_per_piece: int = Field(ge=0, description="paise")
    overhead_total: int = Field(0, ge=0, description="paise")
    daily_wage: int = Field(gt=0, description="paise")
    actor: str | None = None


@router.post("/requests/{request_id}/offer")
def offer_request(request_id: int, body: OfferIn, p: Me, s: DB):
    r = _request(s, p, request_id)
    _run(s, requests.offer, r, body.sheet.model_dump(mode="json"), body.material_per_piece, body.overhead_total, body.daily_wage,
         act(p, body.actor), _today())
    return requests.federation_out(s, r)


class ConfirmIn(BaseModel):
    amount: int = Field(ge=0, description="paise; 0 only when the terms ask for no deposit")
    ref: str = Field("", max_length=80, description="UTR or cheque number")
    day: date | None = None
    actor: str | None = None


@router.post("/requests/{request_id}/confirm")
def confirm_request(request_id: int, body: ConfirmIn, p: Me, s: DB):
    r = _request(s, p, request_id)
    o = _run(s, requests.confirm, r, body.amount, body.ref, body.day or _today(), act(p, body.actor))
    return {"order": o.id, "status": o.status}


@router.post("/requests/{request_id}/link")
def relink_request(request_id: int, p: Me, s: DB):
    """A new private page for a buyer who lost theirs. In this answer only."""
    return _private({"path": f"/request#{_run(s, requests.new_link, _request(s, p, request_id), act(p))}"})


class SwitchIn(BaseModel):
    on: bool


@router.post("/requests-form")
def request_switch(body: SwitchIn, p: Me, s: DB):
    _run(s, requests.set_open, body.on, act(p))
    return {"open": body.on}


# ---- federations ----

class Where(BaseModel):
    state: Short
    district: Short
    serves: list[Short] = Field([], max_length=40)


class FederationIn(Where):
    id: Short
    name: Short
    bearer_name: str = Field(min_length=1, max_length=80)
    bearer_phone: Short
    bearer_password: str = Field(max_length=256, description="temporary; changed at the first sign-in")


@router.post("/federations")
def add_federation(body: FederationIn, p: Me, s: DB):
    """A federation and its first office bearer, in one step. It is not listed for buyers yet."""
    if why := password.problem(body.bearer_password):
        raise HTTPException(400, why)

    def both(s: Session) -> Federation:
        phone = onboarding.phone_key(body.bearer_phone)
        if s.query(User).filter(User.phone == phone).first():
            raise WorkflowError("an account with this phone number exists")
        f = requests.add_federation(s, body.id, body.name, body.state, body.district, body.serves, act(p))
        u = User(phone=phone, name=body.bearer_name, role=Role.OFFICE_BEARER, federation_id=f.id, must_change_password=True,
                 password_hash=password.hash_password(body.bearer_password), created_by=act(p))
        s.add(u)
        s.flush()
        record(s, "user.created", act(p), {"user": u.id, "role": u.role, "federation": f.id, "member": None})
        return f
    return requests.federation_row(s, _run(s, both))


def _federation(s: Session, p: Me, federation_id: str) -> Federation:
    f = s.get(Federation, federation_id)
    if f is None:
        raise HTTPException(404, "federation not found")
    need(p.sees_federation(f.id))
    return f


class ListingIn(Where):
    listed: bool


@router.post("/federations/{federation_id}/listing")
def list_federation(federation_id: str, body: ListingIn, p: Me, s: DB):
    """Buyers see a federation only after it has agreed to be listed."""
    f = _federation(s, p, federation_id)
    _run(s, requests.set_listing, f, body.listed, body.state, body.district, body.serves, act(p))
    return requests.federation_row(s, f)


@router.post("/federations/{federation_id}/pause")
def pause_federation(federation_id: str, body: SwitchIn, p: Me, s: DB):
    f = _federation(s, p, federation_id)
    _run(s, requests.pause, f, body.on, act(p))
    return requests.federation_row(s, f)


@router.get("/federations/details")
def federation_rows(p: Me, s: DB):
    return [requests.federation_row(s, f) for f in s.query(Federation).order_by(Federation.name) if p.sees_federation(f.id)]


# ---- the order sheet, the buyer's sample, and each group's copy ----

def _order(s: Session, order_id: int) -> Order:
    o = s.get(Order, order_id)
    if o is None:
        raise HTTPException(404, "order not found")
    return o


@router.get("/orders/{order_id}/sheet")
def order_sheet(order_id: int, s: DB):
    return briefing.view(s, _order(s, order_id))


@router.get("/orders/{order_id}/groups/{group_id}/sheet")
def group_sheet(order_id: int, group_id: str, s: DB):
    if s.get(Group, group_id) is None:
        raise HTTPException(404, "group not found")
    return briefing.view(s, _order(s, order_id), group_id)


@router.post("/orders/{order_id}/rounds")
def send_sample(order_id: int, p: Me, s: DB, by_hand: Annotated[bool, Form()], photo: UploadFile = File(),
                note: Annotated[str | None, Form(max_length=500)] = None, actor: Annotated[str | None, Form()] = None):
    o = _order(s, order_id)
    path = save_upload(str(o.id), photo)
    try:
        r = _run(s, briefing.send_sample, o, path, by_hand, note, act(p, actor))
    except HTTPException:
        Path(path).unlink(missing_ok=True)
        raise
    return {"round": r.round}


class ExtraIn(BaseModel):
    text: str = Field(max_length=500, description="the buyer reads it before agreeing")


@router.post("/orders/{order_id}/extra-sample")
def ask_extra_sample(order_id: int, body: ExtraIn, p: Me, s: DB):
    """The samples in the terms are used up: ask the buyer to agree to one more."""
    _run(s, briefing.ask_extra, _order(s, order_id), body.text, act(p))
    return {"ok": True}


@router.get("/orders/{order_id}/buyer-photos/{index}", include_in_schema=False)
def buyer_photo(order_id: int, index: int, s: DB):
    """What the buyer wants, for the leaders who make it."""
    r = briefing.buyers_request(s, _order(s, order_id))
    if r is None:
        raise HTTPException(404, "photo not found")
    return _own_photo(r, index)


@router.get("/orders/{order_id}/rounds/{round_}/photo", include_in_schema=False)
def round_photo(order_id: int, round_: int, s: DB):
    return _round_photo(s, _order(s, order_id), round_)


@router.post("/orders/{order_id}/groups/{group_id}/copy-sent")
def send_copy(order_id: int, group_id: str, p: Me, s: DB, actor: str | None = None):
    _run(s, briefing.send_copy, _order(s, order_id), group_id, act(p, actor))
    return {"ok": True}


@router.post("/orders/{order_id}/groups/{group_id}/copy-received")
def copy_received(order_id: int, group_id: str, p: Me, s: DB, actor: str | None = None):
    _run(s, briefing.received, _order(s, order_id), group_id, act(p, actor))
    return {"ok": True}


@router.post("/orders/{order_id}/groups/{group_id}/understood")
def sheet_understood(order_id: int, group_id: str, p: Me, s: DB, actor: str | None = None):
    _run(s, briefing.understood, _order(s, order_id), group_id, act(p, actor))
    return {"ok": True}


@router.post("/orders/{order_id}/groups/{group_id}/question")
def ask_question(order_id: int, group_id: str, body: Note, p: Me, s: DB):
    _run(s, briefing.ask, _order(s, order_id), group_id, act(p, body.actor), body.text)
    return {"ok": True}


@router.post("/orders/{order_id}/groups/{group_id}/answer")
def answer_question(order_id: int, group_id: str, body: Note, p: Me, s: DB):
    _run(s, briefing.reply, _order(s, order_id), group_id, body.text, act(p, body.actor))
    return {"ok": True}
