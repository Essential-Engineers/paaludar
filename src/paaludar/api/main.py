import json
import mimetypes
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import (
    advances,
    alerts,
    buyer_update,
    buyer_view,
    calls,
    dashboard,
    delivery,
    disbursements,
    family,
    fulfilment,
    inperson,
    inspection,
    moves,
    onboarding,
    payers,
    payouts,
    production,
    quality,
    scheduler,
    services,
    timeline,
    trades,
)
from .. import requests as buyer_requests
from ..core.money import format_inr
from ..core.payout import Vote
from ..core.schedule import IST
from ..db import get_session, settings
from ..models import (
    Assignment,
    BuyerLink,
    Call,
    Disbursement,
    Federation,
    Group,
    Member,
    Order,
    PayoutLine,
    QualityCheck,
    QualityDecision,
    Transfer,
)
from ..telephony import exotel
from ..telephony import service as telephony
from ..telephony.bridge import Bridge
from .access import Me, act, federation_in_scope, guard, member_in_scope, need
from .auth import router as auth_router
from .intake import router as intake_router
from .materials import router as materials_router
from .onboarding import router as onboarding_router
from .requests import page_router, router as requests_router
from .uploads import save_upload, serve_photo

app = FastAPI(title="Paaludar", description="Bulk orders for SHG federations. Money in integer paise.",
              dependencies=[Depends(guard)],  # every route: sign-in, role and scope (api/access.py)
              docs_url="/docs" if settings.api_docs else None, redoc_url=None,
              openapi_url="/openapi.json" if settings.api_docs else None)
DB = Annotated[Session, Depends(get_session)]
app.include_router(auth_router)
app.include_router(intake_router)
app.include_router(onboarding_router)
app.include_router(requests_router)
app.include_router(materials_router)
app.include_router(page_router)


@app.get("/healthz", include_in_schema=False)
def healthz(s: DB):
    s.execute(select(1))
    if settings.paaludar_env != "production":
        return {"ok": True}
    try:  # written by deploy/nightly.sh once a backup has reached its place off the server
        at = int((Path(settings.upload_dir).parent / "last-backup").read_text())
        age = int((datetime.now(UTC).timestamp() - at) // 3600)
    except (OSError, ValueError):
        age = None
    return {"ok": True, "backup_hours": age}


def _order(s: Session, order_id: int) -> Order:
    o = s.get(Order, order_id)
    if o is None:
        raise HTTPException(404, "order not found")
    return o


def _day(p: Me, day: date | None) -> date:
    """Today in India. Only the demo (its Day bar) and tests may name another day."""
    return day if (settings.paaludar_demo or p.trusted) and day else datetime.now(IST).date()


def _member(s: Session, member_id: str) -> Member:
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    return m


def _run(s: Session, fn, *args):
    try:
        out = fn(s, *args)
        s.commit()
        return out
    except services.WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))


class OrderIn(BaseModel):
    federation_id: str
    buyer: str
    product: str
    trade: str = Field("tailoring", description="who can make it: a key of GET /trades")
    spec: dict = {}
    quantity: int = Field(gt=0)
    price_per_piece: int = Field(ge=0, description="paise")
    material_per_piece: int = Field(ge=0, description="paise")
    overhead_total: int = Field(0, ge=0, description="paise")
    due: date
    checked: bool = Field(default_factory=lambda: inspection.FOR_NEW_ORDERS, description="the federation buys the material; work is checked at each step")


@app.post("/orders")
def create_order(body: OrderIn, p: Me, s: DB):
    federation_in_scope(p, body.federation_id)
    if body.trade not in trades.TRADES:
        raise HTTPException(400, f"unknown trade {body.trade!r}")
    o = Order(**body.model_dump())
    s.add(o)
    s.flush()
    services.record(s, "order.created", act(p, "federation:" + body.federation_id), {"order": o.id, **body.model_dump(mode="json")})
    s.commit()
    return {"id": o.id, "status": o.status}


class QuoteIn(BaseModel):
    daily_wage: int = Field(gt=0, description="paise a member should earn per full day")
    margin_bp: int = Field(1000, ge=0, le=10_000)


@app.post("/orders/{order_id}/quote")
def quote(order_id: int, body: QuoteIn, s: DB):
    q = _run(s, services.quote, _order(s, order_id), body.daily_wage, body.margin_bp)
    return q.__dict__ | {"say": (
        f"Buyer pays {format_inr(q.buyer_price_per_piece)} rupees a piece. "
        f"Your cost is {format_inr(q.cost_per_piece)}. "
        + (f"You lose {format_inr(q.cost_per_piece - q.buyer_price_per_piece)} on every piece." if q.below_cost else
           f"Short of your price by {format_inr(q.gap_per_piece)}." if q.below_floor else "Price covers cost and margin.")
    )}


class Today(BaseModel):
    today: date | None = None  # fixed date for demos and tests


@app.post("/orders/{order_id}/split")
def propose_split(order_id: int, body: Today, s: DB):
    split = _run(s, services.propose_group_split, _order(s, order_id), body.today)
    return split.__dict__


class Approver(BaseModel):
    approver: str | None = None  # ignored for a signed-in user: the actor is who signed in


@app.post("/orders/{order_id}/split/approve")
def approve_split(order_id: int, body: Approver, p: Me, s: DB):
    _run(s, services.approve_group_split, _order(s, order_id), act(p, body.approver))
    return {"status": "split_approved"}


class LeaderSplit(Today):
    leader: str | None = None


@app.post("/orders/{order_id}/groups/{group_id}/split")
def member_split(order_id: int, group_id: str, body: LeaderSplit, p: Me, s: DB):
    return _run(s, services.propose_member_split, _order(s, order_id), group_id, act(p, body.leader), body.today)


class Response(BaseModel):
    accept: int = Field(ge=0)
    day: date | None = None  # tests and the demo's Day bar only


class SplitAdjustIn(BaseModel):
    leader: str | None = None
    numbers: dict[str, int]  # member -> new number; must add up to the same total


@app.post("/orders/{order_id}/groups/{group_id}/split/adjust")
def adjust_member_split(order_id: int, group_id: str, body: SplitAdjustIn, p: Me, s: DB):
    for member_id in body.numbers:
        member_in_scope(s, p, member_id)
    over = _run(s, services.adjust_member_split, _order(s, order_id), group_id, act(p, body.leader), body.numbers)
    return {"over_capacity": over}


@app.post("/assignments/{assignment_id}/respond")
def respond(assignment_id: int, body: Response, p: Me, s: DB):
    """Her number, as she told her leader in person. On a call she answers for herself (calls.py)."""
    day = body.day if p.trusted else _day(p, body.day)
    return {"offers": _run(s, services.respond, _assignment(s, assignment_id), body.accept, day, act(p))}


def _assignment(s: Session, assignment_id: int) -> Assignment:
    a = s.get(Assignment, assignment_id)
    if a is None:
        raise HTTPException(404, "assignment not found")
    return a


class FreeIn(BaseModel):
    why: str  # moves.SILENT
    day: date | None = None


@app.post("/assignments/{assignment_id}/free")
def free_pieces(assignment_id: int, body: FreeIn, p: Me, s: DB):
    """She can't be reached: her unanswered pieces go to the others."""
    return {"offers": _run(s, moves.free, _assignment(s, assignment_id), body.why, act(p), _day(p, body.day))}


@app.get("/orders/{order_id}")
def get_order(order_id: int, s: DB):
    o = _order(s, order_id)
    assignments = s.scalars(select(Assignment).where(Assignment.order_id == order_id).order_by(Assignment.member_id)).all()
    return {
        "id": o.id, "status": o.status, "quantity": o.quantity, "reserve": o.reserve, "trade": o.trade, "checked": o.checked,
        "shares": [{"group": gs.group_id, "capacity": gs.capacity, "proposed": gs.proposed, "approved_by": gs.approved_by} for gs in o.shares],
        "assignments": [{"id": a.id, "member": a.member_id, "proposed": a.proposed, "accepted": a.accepted, "status": a.status} for a in assignments],
        "progress": services.group_progress(s, order_id),
        "fulfilment": fulfilment.totals(o, fulfilment.receipts(s, o)),
    }


@app.get("/orders")
def list_orders(p: Me, s: DB):
    return [o for o in dashboard.orders(s) if p.sees_order(s, s.get(Order, o["id"]))]


@app.get("/dashboard/leader")
def leader_view(order_id: int, group_id: str, day: date, s: DB):
    try:
        return dashboard.leader_view(s, _order(s, order_id), group_id, day)
    except services.WorkflowError as e:
        raise HTTPException(404, str(e))


class Seen(BaseModel):
    day: date
    keys: list[str]  # the items she saw, as the leader view listed them


@app.post("/orders/{order_id}/groups/{group_id}/alerts/seen")
def alerts_seen(order_id: int, group_id: str, body: Seen, s: DB):
    """The leader read these on the dashboard, so the morning call won't repeat them."""
    o = _order(s, order_id)
    items = [it for it in _run(s, alerts.pending, o, group_id, body.day) if it["key"] in body.keys]
    _run(s, alerts.told, o, group_id, body.day, items, "dashboard")
    return {"told": len(items), "not_told": alerts.pending(s, o, group_id, body.day)}


@app.get("/dashboard/federation")
def federation_view(order_id: int, day: date, s: DB):
    return dashboard.federation_view(s, _order(s, order_id), day)


@app.get("/dashboard/federation/today")
def federation_today(order_id: int, day: date, s: DB):
    """What happened on the order that day, for the federation: every group."""
    return timeline.today(s, _order(s, order_id), day)


@app.get("/dashboard/leader/today")
def leader_today(order_id: int, group_id: str, day: date, s: DB):
    """What happened that day for one group. group_id is required, so the guard checks it is hers."""
    return timeline.today(s, _order(s, order_id), day, group_id)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def landing_page(s: DB):
    """What Paaludar is, for anyone who opens the address; the dashboard is one click on. The way to
    the buyers' form shows only while the admin has it open."""
    page = (Path(__file__).parent.parent / "web" / "landing.html").read_text()
    off = [] if buyer_requests.is_open(s) else ["buyers"]
    off.append("nocalls" if settings.calls_members else "calls")
    for part in off:
        page = re.sub(rf"<!--{part}-->.*?<!--/{part}-->", "", page, flags=re.S)
    return page


# ---- the dashboard (frontend/, built by Vite into web/app) ----
# Served through these routes rather than a static mount, so each sits under the guard's POLICY.
# Never on api/public.py. The JSON views at /dashboard/federation and /dashboard/leader are separate routes.
APP_DIR = Path(__file__).parent.parent / "web" / "app"
ASSET_TYPES = {".js", ".css", ".svg", ".png", ".woff2"}
NOT_BUILT = ("<!doctype html><meta charset=utf-8><title>Paaludar</title><p>This dashboard has not been built. "
             "Run <code>npm run build</code> in <code>frontend/</code>.</p>")


def _built_assets() -> dict[str, Path]:
    """The files Vite wrote to assets/, by name: regular files only (no links, no dotfiles), of the
    types the page loads. A request is answered only from this listing, so the path served always
    comes from the build directory, never from the request."""
    folder = APP_DIR / "assets"
    if not folder.is_dir():
        return {}
    return {f.name: Path(f.path) for f in os.scandir(folder)
            if f.is_file(follow_symlinks=False) and not f.name.startswith(".") and Path(f.name).suffix in ASSET_TYPES}


def _demo_script() -> str | None:
    """The demo extras' built file, from Vite's manifest."""
    manifest = APP_DIR / ".vite" / "manifest.json"
    if not manifest.is_file():
        return None
    return json.loads(manifest.read_text()).get("src/demo/main.tsx", {}).get("file")


@app.get("/dashboard", include_in_schema=False)
def dashboard_redirect():
    return RedirectResponse("/dashboard/", status_code=308)


@app.get("/dashboard/", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page():
    """The leader and federation screens. With PAALUDAR_DEMO the demo file's script is added; without
    it the page and every file it loads carry no demo code (frontend/scripts/check-dist.mjs checks the build)."""
    index = APP_DIR / "index.html"
    if not index.is_file():
        return HTMLResponse(NOT_BUILT, status_code=503)
    html = index.read_text()
    if settings.paaludar_demo and (demo := _demo_script()):
        html = html.replace('<script type="module"', f'<script type="module" crossorigin src="/dashboard/{demo}"></script>\n'
                            '  <script type="module"', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/dashboard/assets/{name}", include_in_schema=False)
def dashboard_asset(name: str):
    """A built file. Names carry a content hash, so they can be cached for good. The demo file
    does not exist outside demo mode."""
    path = _built_assets().get(name)
    if path is None or (path.name.startswith("demo-") and not settings.paaludar_demo):
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0],
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


FONTS = {f.name: f for f in (Path(__file__).parent.parent / "web" / "fonts").glob("*.woff2")}


@app.get("/fonts/{name}", include_in_schema=False)
def font(name: str):
    """Paaludar's typeface, for every page, so no page asks another site for one. Answered from the
    list above, never from a path in the request. A changed file gets a new number in its name."""
    path = FONTS.get(name)
    if path is None:
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="font/woff2", headers={"Cache-Control": "public, max-age=31536000, immutable"})


WORDS = {f.name: f for f in (Path(__file__).parent.parent / "web" / "i18n").iterdir()
         if f.name == "i18n.js" or re.fullmatch(r"(site|demo)\.[a-z]{2}\.json", f.name)}


@app.get("/i18n/{name}", include_in_schema=False)
def words(name: str):
    """The public pages in the reader's language: the script, and one file of words per language. The
    dashboard has its own copy in its build. Answered from the list above, like the fonts."""
    path = WORDS.get(name)
    if path is None or (path.name.startswith("demo.") and not settings.paaludar_demo):
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="text/javascript" if path.suffix == ".js" else "application/json",
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/groups")
def groups(p: Me, s: DB):
    return [{"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id, "members": sum(1 for m in g.members if m.status != "left"),
             "pending": sum(1 for m in g.members if m.status == "pending"), "trades": onboarding.group_trades(g),
             "federation": g.federation_id}
            for g in s.scalars(select(Group).order_by(Group.id)) if p.sees_group(s, g)]


@app.get("/federations")
def federations(p: Me, s: DB):
    mine = {g.federation_id for g in s.scalars(select(Group)) if p.sees_group(s, g)}
    return [{"id": f.id, "name": f.name} for f in s.scalars(select(Federation).order_by(Federation.id))
            if p.sees_federation(f.id) or f.id in mine]


@app.get("/ledger/verify")
def verify(s: DB):
    n, bad = services.verify_log(s)
    return {"entries": n, "intact": bad is None, "first_bad_seq": bad}


# ---- week 2: check-ins, moves, calls, quality ----

class CheckInIn(BaseModel):
    member_id: str
    day: date
    made: int = Field(ge=0)
    channel: str = "dashboard"  # leader entering it for a member


@app.post("/orders/{order_id}/checkins")
def checkin(order_id: int, body: CheckInIn, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    row = _run(s, production.record_checkin, _order(s, order_id), body.member_id, body.day, body.made, body.channel)
    return {"id": row.id, "made": row.made}


class AbsenceIn(BaseModel):
    member_id: str
    start: date
    days: int = Field(ge=1, le=30)
    reason: str = Field(pattern="^(illness|farm work|family event|other)$")
    actor: str | None = None  # signed in: her leader, who was told in person; a call: the member herself


@app.post("/orders/{order_id}/absences")
def record_absence(order_id: int, body: AbsenceIn, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    row = _run(s, production.record_absence, _order(s, order_id), body.member_id, body.start, body.days,
               body.reason, act(p, body.actor))
    return {"id": row.id, "start": row.start, "days": row.days}


@app.get("/orders/{order_id}/progress")
def order_progress(order_id: int, today: date, s: DB):
    o = _order(s, order_id)
    if o.started_on is None:
        raise HTTPException(409, "production has not started")
    return production.progress_report(s, o, today)


def _transfer_out(t: Transfer) -> dict:
    return {"id": t.id, "from": t.from_member, "to": t.to_member, "pieces": t.pieces, "status": t.status,
            "reserve_pieces": t.reserve_pieces}


class ReserveOffer(BaseModel):
    group: str
    member: str
    reserve_pieces: int = Field(gt=0)
    pieces: int = Field(gt=0)


class ReserveRelease(BaseModel):
    day: date
    revision: int
    offers: list[ReserveOffer]


@app.post("/orders/{order_id}/reserve/release")
def release_reserve(order_id: int, body: ReserveRelease, p: Me, s: DB):
    if not (p.trusted or settings.paaludar_demo) and body.day != datetime.now(IST).date():
        raise HTTPException(409, "refresh the order for today before releasing reserve work")
    offers = [x.model_dump() for x in body.offers]
    rows = _run(s, fulfilment.release, _order(s, order_id), body.day, body.revision, offers, act(p))
    return [_transfer_out(t) for t in rows]


@app.post("/orders/{order_id}/reserve/withdraw")
def withdraw_reserve(order_id: int, ids: list[int], p: Me, s: DB):
    return {"withdrawn": _run(s, fulfilment.withdraw, _order(s, order_id), ids, act(p))}


@app.get("/orders/{order_id}/members/{member_id}/moves")
def move_options(order_id: int, member_id: str, day: date, s: DB):
    """What she has left to make, who in her group could be asked for it, and a suggestion."""
    return moves.options(s, _order(s, order_id), _member(s, member_id), day)


class MoveIn(BaseModel):
    offers: dict[str, Annotated[int, Field(ge=0, le=1_000_000)]] = Field(description="member -> pieces to ask her for")
    day: date | None = None  # tests and the demo's Day bar only
    actor: str | None = None


@app.post("/orders/{order_id}/members/{member_id}/moves")
def offer_moves(order_id: int, member_id: str, body: MoveIn, p: Me, s: DB):
    rows = _run(s, moves.offer, _order(s, order_id), _member(s, member_id), body.offers, _day(p, body.day), act(p, body.actor))
    return [_transfer_out(t) for t in rows]


class GiveBackIn(BaseModel):
    member_id: str | None = None  # one member's unmade pieces; without it, the part of the share no member has
    pieces: int | None = Field(None, gt=0)
    actor: str | None = None


@app.post("/orders/{order_id}/groups/{group_id}/give-back")
def give_back(order_id: int, group_id: str, body: GiveBackIn, p: Me, s: DB):
    m = member_in_scope(s, p, body.member_id) if body.member_id else None
    return {"pieces": _run(s, moves.give_back, _order(s, order_id), group_id, act(p, body.actor), m, body.pieces)}


@app.post("/transfers/{transfer_id}/withdraw")
def withdraw_move(transfer_id: int, p: Me, s: DB):
    t = s.get(Transfer, transfer_id)
    if t is None:
        raise HTTPException(404, "transfer not found")
    _run(s, moves.withdraw, t, act(p))
    return _transfer_out(t)


@app.post("/orders/{order_id}/moves")
def propose_moves(order_id: int, body: Today, s: DB):
    return [_transfer_out(t) for t in _run(s, production.propose_moves, _order(s, order_id), body.today or date.today())]


class TransferResponse(BaseModel):
    accept: bool
    day: date | None = None


@app.post("/transfers/{transfer_id}/respond")
def respond_transfer(transfer_id: int, body: TransferResponse, p: Me, s: DB):
    t = s.get(Transfer, transfer_id)
    if t is None:
        raise HTTPException(404, "transfer not found")
    return _transfer_out(_run(s, production.respond_transfer, t, body.accept, _day(p, body.day)))


def _turn_out(call: Call, turn) -> dict:
    return {"call": call.id, "say": turn.say, "done": turn.done, "language": call.state["lang"]}


class CallStart(BaseModel):
    flow: str = Field(pattern="^(checkin|accept|offer|statement|account|leader)$")
    member_id: str
    order_id: int
    day: date | None = None
    ref_id: int | None = None  # assignment id for accept, transfer id for offer, payout line id for statement
    language: Literal["en", "kn", "hi"] | None = None  # this call only; her own language if left out
    # flow "account": no ref_id; the order is the one she is being paid for
    # flow "leader": no ref_id; day is the morning of the call, about the evening before


@app.post("/calls")
def start_call(body: CallStart, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    need(p.sees_order(s, _order(s, body.order_id)))
    call, turn = _run(s, calls.start_call, body.flow, body.member_id, body.order_id, body.day or date.today(), body.ref_id,
                      body.language)
    return _turn_out(call, turn)


@app.post("/orders/{order_id}/checkins/call")
def checkin_round(order_id: int, body: Today, s: DB):
    started = _run(s, calls.start_checkin_calls, _order(s, order_id), body.today or date.today())
    return [_turn_out(c, t) | {"member": c.member_id} for c, t in started]


class CallInput(BaseModel):
    digits: str | None = None
    speech: str | None = None  # ASR transcript


@app.post("/calls/{call_id}/input")
def call_input(call_id: int, body: CallInput, s: DB):
    call = s.get(Call, call_id)
    if call is None:
        raise HTTPException(404, "call not found")
    turn = _run(s, calls.call_input, call, body.digits, body.speech)
    return _turn_out(call, turn)


@app.post("/orders/{order_id}/sample")
def upload_sample(order_id: int, s: DB, p: Me, photo: UploadFile = File(), actor: Annotated[str | None, Form()] = None):
    o = _order(s, order_id)
    _run(s, production.set_sample, o, save_upload(str(order_id), photo), act(p, actor))
    return {"sample_photo": o.sample_photo}


@app.post("/orders/{order_id}/photos")
def upload_photo(order_id: int, s: DB, p: Me, member_id: Annotated[str, Form()], photo: UploadFile = File()):
    member_in_scope(s, p, member_id)
    o = _order(s, order_id)
    qc = _run(s, production.add_photo, o, member_id, save_upload(str(order_id), photo), quality.checker())
    return {"id": qc.id, "checker": qc.checker, "flags": qc.flags, "decision": qc.decision}


@app.get("/orders/{order_id}/sample/photo", include_in_schema=False)
def sample_photo(order_id: int, s: DB):
    return serve_photo(_order(s, order_id).sample_photo)


@app.get("/quality/{check_id}/photo", include_in_schema=False)
def check_photo(check_id: int, s: DB):
    qc = s.get(QualityCheck, check_id)
    return serve_photo(qc.photo if qc else None)


class QualityIn(BaseModel):
    leader: str | None = None
    decision: QualityDecision
    note: str | None = None


@app.post("/quality/{check_id}/decide")
def decide_quality(check_id: int, body: QualityIn, p: Me, s: DB):
    qc = s.get(QualityCheck, check_id)
    if qc is None:
        raise HTTPException(404, "check not found")
    _run(s, production.decide_quality, qc, act(p, body.leader), body.decision, body.note)
    return {"id": qc.id, "decision": qc.decision}


# ---- week 3: delivery ----

class HandoverIn(BaseModel):
    member_id: str
    handed_in: int = Field(ge=0)
    passed: int = Field(ge=0, description="pieces that passed the leader's check")
    material_faults: int = Field(0, ge=0, description="of those that did not pass, spoiled by faulty material")
    leader: str | None = None


@app.post("/orders/{order_id}/handovers")
def handover(order_id: int, body: HandoverIn, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    h = _run(s, delivery.record_handover, _order(s, order_id), body.member_id, body.handed_in, body.passed,
             act(p, body.leader), body.material_faults)
    return {"member": h.member_id, "handed_in": h.handed_in, "passed": h.passed, "paid": h.paid}


class ReceiptIn(BaseModel):
    day: date
    sent: int = Field(ge=0)
    accepted: int = Field(ge=0, description="pieces the buyer accepted")
    tagged: dict[str, int] = Field({}, description="member -> rejects traced to her by tag")
    buyer_ref: str | None = None
    actor: str | None = None


@app.post("/orders/{order_id}/groups/{group_id}/receipt")
def receipt(order_id: int, group_id: str, body: ReceiptIn, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, delivery.record_delivery, o, group_id, body.day, body.sent, body.accepted, body.tagged, body.buyer_ref,
         act(p, body.actor))
    return delivery.delivery_report(s, o, group_id)


class Actor(BaseModel):
    actor: str | None = None  # ignored for a signed-in user: the actor is who signed in


@app.post("/orders/{order_id}/groups/{group_id}/close")
def close_delivery(order_id: int, group_id: str, body: Actor, p: Me, s: DB):
    o = _order(s, order_id)
    updates = _run(s, delivery.close_delivery, o, group_id, act(p, body.actor))
    return {"order_status": o.status, "members": [u.__dict__ for u in updates]}


@app.get("/orders/{order_id}/groups/{group_id}/delivery")
def delivery_report(order_id: int, group_id: str, s: DB):
    return delivery.delivery_report(s, _order(s, order_id), group_id)


class PayoutIn(BaseModel):
    leader: str | None = None
    fund_bp: int = Field(1000, ge=0, le=10_000, description="share kept in the group fund, after costs")


@app.post("/orders/{order_id}/groups/{group_id}/payout")
def prepare_payout(order_id: int, group_id: str, body: PayoutIn, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, payouts.prepare_payout, o, group_id, body.fund_bp, act(p, body.leader))
    return payouts.payout_report(s, o, group_id)


@app.get("/orders/{order_id}/groups/{group_id}/payout")
def payout_report(order_id: int, group_id: str, s: DB):
    try:
        return payouts.payout_report(s, _order(s, order_id), group_id)
    except services.WorkflowError as e:
        raise HTTPException(404, str(e))


class LeaderIn(BaseModel):
    leader: str | None = None


@app.post("/orders/{order_id}/groups/{group_id}/payout/vote")
def open_vote(order_id: int, group_id: str, body: LeaderIn, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, payouts.open_vote, o, group_id, act(p, body.leader))
    return payouts.payout_report(s, o, group_id)


def _line(s: Session, line_id: int) -> PayoutLine:
    line = s.get(PayoutLine, line_id)
    if line is None:
        raise HTTPException(404, "statement not found")
    return line


class ResolveIn(BaseModel):
    leader: str | None = None
    note: str


@app.post("/payout-lines/{line_id}/resolve")
def resolve_dispute(line_id: int, body: ResolveIn, p: Me, s: DB):
    line = _line(s, line_id)
    _run(s, payouts.resolve_dispute, line, act(p, body.leader), body.note)
    return payouts.statement(line)


# ---- face to face, on a signed-in phone, with her own PIN (inperson.py) ----

class HerPin(BaseModel):
    pin: str = Field(pattern=r"^\d{4}$", repr=False)
    actor: str | None = None


class HerVote(HerPin):
    vote: Literal["approve", "dispute"] | None = None  # left out: she only wants to see her statement


@app.post("/payout-lines/{line_id}/in-person")
def statement_in_person(line_id: int, body: HerVote, p: Me, s: DB):
    """A wrong PIN is an answer, not an error: the miss has to be saved."""
    return _run(s, inperson.statement, _line(s, line_id), body.pin, act(p, body.actor), body.vote and Vote(body.vote))


class HerAccount(HerPin):
    accept: bool | None = None


@app.post("/members/{member_id}/payout-account/in-person")
def account_in_person(member_id: str, body: HerAccount, p: Me, s: DB):
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    return _run(s, inperson.account, m, body.pin, act(p, body.actor), body.accept)


class PinIn(BaseModel):
    pin: str = Field(pattern=r"^\d{4}$")
    actor: str | None = None


@app.post("/members/{member_id}/pin")
def set_pin(member_id: str, body: PinIn, p: Me, s: DB):
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    _run(s, payouts.set_pin, m, body.pin, act(p, body.actor))
    return {"member": m.id, "pin_set": True}


@app.post("/orders/{order_id}/groups/{group_id}/payout/release")
def release_payout(order_id: int, group_id: str, body: Actor, p: Me, s: DB):
    """Pay each member, or list the payments to make when the federation pays by hand. Needs the group's approval."""
    o = _order(s, order_id)
    _run(s, disbursements.release, o, group_id, act(p, body.actor), payers.payer())
    return payouts.payout_report(s, o, group_id)


@app.post("/payout-lines/{line_id}/retry")
def retry_payment(line_id: int, body: Actor, p: Me, s: DB):
    line = _line(s, line_id)
    _run(s, disbursements.retry, line, act(p, body.actor), payers.payer())
    return payouts.statement(line)


# ---- paying by hand (disbursements.record_paid) ----

def _payment(s: Session, disbursement_id: int) -> Disbursement:
    d = s.get(Disbursement, disbursement_id)
    if d is None:
        raise HTTPException(404, "payment not found")
    return d


@app.post("/payments/{disbursement_id}/account")
def payment_account(disbursement_id: int, body: Actor, p: Me, s: DB):
    """The full account to pay. A POST because the look itself is recorded."""
    return _run(s, disbursements.pay_to, _payment(s, disbursement_id), act(p, body.actor))


class PaidIn(BaseModel):
    actor: str | None = None
    how: Literal["upi", "bank", "cash"]
    ref: str | None = Field(None, max_length=60, description="the bank's reference (UTR); not for cash")
    day: date | None = None
    pin: str | None = Field(None, pattern=r"^\d{4}$", repr=False, description="cash only: her own PIN, keyed by her")


@app.post("/payments/{disbursement_id}/paid")
def payment_paid(disbursement_id: int, body: PaidIn, p: Me, s: DB):
    today = datetime.now(IST).date()
    return _run(s, disbursements.record_paid, _payment(s, disbursement_id), act(p, body.actor), body.how, body.ref,
                body.day or today, today, body.pin)


class UnpaidIn(BaseModel):
    actor: str | None = None
    reason: str = Field(min_length=1, max_length=200)


@app.post("/payments/{disbursement_id}/unpaid")
def payment_unpaid(disbursement_id: int, body: UnpaidIn, p: Me, s: DB):
    _run(s, disbursements.record_unpaid, _payment(s, disbursement_id), act(p, body.actor), body.reason)
    return {"ok": True}


class AccountIn(BaseModel):
    actor: str | None = None
    upi_id: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None


@app.put("/members/{member_id}/payout-account")
def set_payout_account(member_id: str, body: AccountIn, p: Me, s: DB):
    """Her leader replacing an existing account only proposes it: she confirms on a call (flow "account") or in person."""
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    d, waiting = _run(s, disbursements.set_account, m, act(p, body.actor), body.upi_id, body.bank_account, body.ifsc)
    return {"member": m.id, "method": d.method, "to": d.masked, "pending": waiting}


class DeductionIn(BaseModel):
    actor: str | None = None  # the federation
    amount: int  # paise
    reason: str


@app.post("/orders/{order_id}/groups/{group_id}/buyer-deduction")
def buyer_deduction(order_id: int, group_id: str, body: DeductionIn, p: Me, s: DB):
    """O-20: the buyer paid less for this group's pieces. Its payout is worked out again and voted again."""
    o = _order(s, order_id)
    po = _run(s, payouts.record_deduction, o, group_id, body.amount, body.reason, act(p, body.actor))
    return payouts.payout_report(s, o, group_id) if po is not None else {"group": group_id, "payout": None}


class AllowShared(BaseModel):
    actor: str | None = None  # the federation
    note: str  # what was checked, e.g. "mother and daughter, one household account"


@app.post("/members/{member_id}/shared-account/allow")
def allow_shared_account(member_id: str, body: AllowShared, p: Me, s: DB):
    """X-10: one account behind two members holds their payments until the federation clears it."""
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    return _run(s, disbursements.allow_shared, m, act(p, body.actor), body.note)


class GroupAccountIn(BaseModel):
    actor: str | None = None
    bank_account: str
    ifsc: str


@app.put("/groups/{group_id}/payout-account")
def set_group_account(group_id: str, body: GroupAccountIn, p: Me, s: DB):
    g = s.get(Group, group_id)
    if g is None:
        raise HTTPException(404, "group not found")
    d = _run(s, disbursements.set_group_account, g, act(p, body.actor), body.bank_account, body.ifsc)
    return {"group": g.id, "to": d.masked}


class BuyerPaymentIn(BaseModel):
    actor: str | None = None
    amount: int = Field(gt=0, description="paise")
    ref: str = Field(min_length=1, description="UTR or cheque number")
    day: date | None = None


@app.post("/orders/{order_id}/buyer-payments")
def record_buyer_payment(order_id: int, body: BuyerPaymentIn, p: Me, s: DB):
    """Release is refused until the buyer's money for that group is recorded here."""
    o = _order(s, order_id)
    bp = _run(s, disbursements.record_buyer_payment, o, act(p, body.actor), body.amount, body.ref, body.day or date.today())
    paid = disbursements.buyer_paid(s, o.id)
    return {"order": o.id, "payment": bp.id, "amount": bp.amount, "ref": bp.ref, "paid_total": paid,
            "paid_total_inr": format_inr(paid)}


class NextRoundIn(BaseModel):
    due: date
    day: date | None = None  # tests and the demo's Day bar only


@app.post("/orders/{order_id}/next-round")
def next_round(order_id: int, body: NextRoundIn, p: Me, s: DB):
    """A linked order for the pieces the buyer still hasn't got."""
    o = _run(s, family.next_round, _order(s, order_id), body.due, _day(p, body.day), act(p))
    return {"order": o.id, "quantity": o.quantity}


class CancelIn(BaseModel):
    by: Literal["buyer", "federation"]
    reason: str = Field(min_length=1, max_length=300, description="the buyer reads it")
    kept: int = Field(0, ge=0, description="paise already spent beyond the accepted pieces, when the buyer cancels")


@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int, body: CancelIn, p: Me, s: DB):
    o = _run(s, family.cancel, _order(s, order_id), body.by, body.reason, body.kept, act(p))
    return family.view(s, o)


@app.post("/orders/{order_id}/refunds")
def record_refund(order_id: int, body: BuyerPaymentIn, p: Me, s: DB):
    """The federation has paid the buyer back from its own bank account. Nothing is paid from here."""
    o = _order(s, order_id)
    _run(s, family.refund, o, body.amount, body.ref, body.day or date.today(), act(p))
    return family.view(s, o)["money"]


class BuyerUpdateIn(BaseModel):
    day: date
    language: Literal["en", "hi", "kn"] = "en"


@app.post("/orders/{order_id}/buyer-update")
def draft_buyer_update(order_id: int, body: BuyerUpdateIn, s: DB):
    """A progress update for the buyer, from the logged numbers. Nothing is sent: the office bearer
    reads it, edits it if she wants, and sends it herself."""
    return _run(s, buyer_update.draft, _order(s, order_id), body.day, body.language)


# ---- the buyer's private tracking link (buyer_view.py) ----

class BuyerLinkIn(BaseModel):
    days: int = Field(buyer_view.DEFAULT_DAYS, ge=1, le=buyer_view.MAX_DAYS, description="how long the link works")


@app.post("/orders/{order_id}/buyer-links")
def create_buyer_link(order_id: int, body: BuyerLinkIn, p: Me, s: DB):
    """A private, read-only tracking link for the buyer. The token is in this response only: send the
    buyer the whole link. The token sits after '#', so browsers never send it to the server in the URL."""
    link, token = _run(s, buyer_view.create, _order(s, order_id), act(p), body.days)
    return {"id": link.id, "path": f"/track#{token}", "expires_at": link.expires_at}


@app.get("/orders/{order_id}/buyer-links")
def list_buyer_links(order_id: int, s: DB):
    return buyer_view.links(s, _order(s, order_id))


@app.post("/orders/{order_id}/buyer-links/{link_id}/revoke")
def revoke_buyer_link(order_id: int, link_id: int, p: Me, s: DB):
    link = s.get(BuyerLink, link_id)
    if link is None or link.order_id != order_id:
        raise HTTPException(404, "link not found")
    _run(s, buyer_view.revoke, link, act(p))
    return {"id": link.id, "active": False}


PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
           "X-Frame-Options": "DENY"}


@app.get("/track", response_class=HTMLResponse, include_in_schema=False)
def track_page():
    """The buyer's tracking page. It reads the token from the link's '#' part and asks /track/view."""
    return HTMLResponse((Path(__file__).parent.parent / "web" / "buyer.html").read_text(), headers=PRIVATE)


class TrackIn(BaseModel):
    token: str = Field(max_length=200)


@app.post("/track/view")
def track_view(body: TrackIn, s: DB):
    """One order, as its buyer may see it (buyer_view.view). Revoked, expired and unknown links all 404."""
    o = buyer_view.resolve(s, body.token)
    if o is None:
        raise HTTPException(404, "This link is not active. Ask the federation for a new one.")
    out = buyer_view.view(s, o, datetime.now(IST).date())
    s.commit()  # when the buyer last looked
    return JSONResponse(jsonable_encoder(out), headers=PRIVATE)


@app.post("/orders/{order_id}/groups/{group_id}/payout/retry-fund")
def retry_fund(order_id: int, group_id: str, body: Actor, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, disbursements.retry_fund, o, group_id, act(p, body.actor), payers.payer())
    return payouts.payout_report(s, o, group_id)


class AdvanceOffer(BaseModel):
    actor: str | None = None  # the federation, as "<federation id>:<role>"
    amount: int  # paise


class AdvanceAnswer(BaseModel):
    leader: str | None = None
    accept: bool


@app.post("/orders/{order_id}/groups/{group_id}/advance")
def offer_advance(order_id: int, group_id: str, body: AdvanceOffer, p: Me, s: DB):
    """Money for material before the buyer pays (D4, provisional). Nothing moves until her leader says yes."""
    o = _order(s, order_id)
    _run(s, advances.offer, o, group_id, body.amount, act(p, body.actor))
    return advances.view(s, o, group_id)


@app.post("/orders/{order_id}/groups/{group_id}/advance/answer")
def answer_advance(order_id: int, group_id: str, body: AdvanceAnswer, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, advances.respond, o, group_id, body.accept, act(p, body.leader), payers.payer())
    return advances.view(s, o, group_id)


@app.post("/orders/{order_id}/groups/{group_id}/advance/retry")
def retry_advance(order_id: int, group_id: str, body: Actor, p: Me, s: DB):
    o = _order(s, order_id)
    _run(s, advances.retry, o, group_id, act(p, body.actor), payers.payer())
    return advances.view(s, o, group_id)


@app.get("/calls/schedule")
def call_schedule(day: date, p: Me, s: DB):
    """Every scheduled call for the day and how it went, and whom nobody reached, in her federation."""
    mine = {m.id for m in s.scalars(select(Member)) if p.sees_member(s, m)}
    return {"day": day, "calls": [c for c in scheduler.jobs_for(s, day) if c["member"] in mine],
            "unreached": [{"member": j.member_id, "order": j.order_id, "flow": j.flow, "attempts": j.attempt}
                          for j in scheduler.gave_up(s, day) if j.member_id in mine]}


# ---- real phone calls (Exotel) ----

class DialIn(CallStart):
    to: str | None = None  # ring this test phone instead of the member's number (must be allowlisted)


@app.post("/calls/dial")
def dial(body: DialIn, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    need(p.sees_order(s, _order(s, body.order_id)))
    try:
        to = body.to or (settings.demo_ring_to if settings.paaludar_demo else None)  # never a simulated member's number
        call = telephony.place_call(s, body.flow, body.member_id, body.order_id, body.day or date.today(), body.ref_id, to)
    except services.WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    except exotel.TelephonyError as e:
        s.rollback()
        raise HTTPException(502, str(e))
    return {"call": call.id, "exotel_sid": call.provider_sid, "dialled": call.dialled}


@app.get("/calls/{call_id}/progress")
def call_progress(call_id: int, p: Me, s: DB):
    """PAALUDAR_DEMO: what a real call has reached, so the dashboard can follow it while she talks."""
    call = s.get(Call, call_id)
    if call is None:
        raise HTTPException(404, "call not found")
    member_in_scope(s, p, call.member_id)
    st = call.state or {}
    return {"call": call.id, "done": call.done, "status": call.provider_status, "step": st.get("state"), "say": st.get("say")}


@app.post("/exotel/status")
async def exotel_status(request: Request, s: DB):
    form = dict(await request.form())
    call = s.scalars(select(Call).where(Call.provider_sid == form.get("CallSid"))).first()
    if call:
        call.provider_status = str(form.get("Status"))
        services.record(s, "call.status", "exotel", {"call": call.id, "status": call.provider_status})
        s.commit()
        if call.provider_status not in ("queued", "ringing", "in-progress"):
            telephony.forget_audio(call.id)  # also when she never picked up; a mid-call status only costs speed
            scheduler.call_ended(s, call, datetime.now(UTC))  # retry if the scheduler placed it and she missed it
            s.commit()
    return {"ok": True}


@app.websocket("/exotel/stream")
async def exotel_stream(ws: WebSocket):
    # Exotel may move ?token=... from the URL into start.custom_parameters, so the bridge
    # checks it there when it is not on the URL. Nothing plays before the token matches.
    got = ws.query_params.get("token")
    if got is not None and got != settings.exotel_stream_token:
        await ws.close(code=1008)
        return
    await ws.accept()
    await Bridge(ws, verified=got is not None or not settings.exotel_stream_token,
                 token=settings.exotel_stream_token).run()
