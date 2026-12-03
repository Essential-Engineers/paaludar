import shutil
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import advances, alerts, buyer_update, calls, dashboard, delivery, disbursements, payers, payouts, production, quality, scheduler, services
from ..core.money import format_inr
from ..db import get_session, settings
from ..telephony import exotel
from ..telephony import service as telephony
from ..telephony.bridge import Bridge
from .intake import router as intake_router
from ..models import (Assignment, Call, Federation, Group, Member, Order, PayoutLine, QualityCheck, QualityDecision,
                      Transfer)

app = FastAPI(title="Paaludar", description="Bulk orders for SHG federations. Money in integer paise.")
DB = Annotated[Session, Depends(get_session)]
app.include_router(intake_router)


def _order(s: Session, order_id: int) -> Order:
    o = s.get(Order, order_id)
    if o is None:
        raise HTTPException(404, "order not found")
    return o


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
    spec: dict = {}
    quantity: int = Field(gt=0)
    price_per_piece: int = Field(ge=0, description="paise")
    material_per_piece: int = Field(ge=0, description="paise")
    overhead_total: int = Field(0, ge=0, description="paise")
    due: date


@app.post("/orders")
def create_order(body: OrderIn, s: DB):
    o = Order(**body.model_dump())
    s.add(o)
    s.flush()
    services.record(s, "order.created", "federation:" + body.federation_id, {"order": o.id, **body.model_dump(mode="json")})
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
    approver: str


@app.post("/orders/{order_id}/split/approve")
def approve_split(order_id: int, body: Approver, s: DB):
    _run(s, services.approve_group_split, _order(s, order_id), body.approver)
    return {"status": "split_approved"}


class LeaderSplit(Today):
    leader: str


@app.post("/orders/{order_id}/groups/{group_id}/split")
def member_split(order_id: int, group_id: str, body: LeaderSplit, s: DB):
    return _run(s, services.propose_member_split, _order(s, order_id), group_id, body.leader, body.today)


class Response(BaseModel):
    accept: int = Field(ge=0)


class SplitAdjustIn(BaseModel):
    leader: str
    numbers: dict[str, int]  # member -> new number; must add up to the same total


@app.post("/orders/{order_id}/groups/{group_id}/split/adjust")
def adjust_member_split(order_id: int, group_id: str, body: SplitAdjustIn, s: DB):
    over = _run(s, services.adjust_member_split, _order(s, order_id), group_id, body.leader, body.numbers)
    return {"over_capacity": over}


@app.post("/assignments/{assignment_id}/respond")
def respond(assignment_id: int, body: Response, s: DB):
    a = s.get(Assignment, assignment_id)
    if a is None:
        raise HTTPException(404, "assignment not found")
    return {"offers": _run(s, services.respond, a, body.accept)}


@app.get("/orders/{order_id}")
def get_order(order_id: int, s: DB):
    o = _order(s, order_id)
    assignments = s.scalars(select(Assignment).where(Assignment.order_id == order_id).order_by(Assignment.member_id)).all()
    return {
        "id": o.id, "status": o.status, "quantity": o.quantity, "reserve": o.reserve,
        "shares": [{"group": gs.group_id, "capacity": gs.capacity, "proposed": gs.proposed, "approved_by": gs.approved_by} for gs in o.shares],
        "assignments": [{"id": a.id, "member": a.member_id, "proposed": a.proposed, "accepted": a.accepted, "status": a.status} for a in assignments],
        "progress": services.group_progress(s, order_id),
    }


@app.get("/orders")
def list_orders(s: DB):
    return dashboard.orders(s)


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


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page():
    """The leader and federation screens. Served by this (localhost) app only, never by api/public.py."""
    return (Path(__file__).parent.parent / "web" / "dashboard.html").read_text()


@app.get("/groups")
def groups(s: DB):
    return [{"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id, "members": len(g.members)}
            for g in s.scalars(select(Group).order_by(Group.id))]


@app.get("/federations")
def federations(s: DB):
    return [{"id": f.id, "name": f.name} for f in s.scalars(select(Federation).order_by(Federation.id))]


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
def checkin(order_id: int, body: CheckInIn, s: DB):
    row = _run(s, production.record_checkin, _order(s, order_id), body.member_id, body.day, body.made, body.channel)
    return {"id": row.id, "made": row.made}


class AbsenceIn(BaseModel):
    member_id: str
    start: date
    days: int = Field(ge=1, le=30)
    reason: str = Field(pattern="^(illness|farm work|family event|other)$")
    actor: str  # the member, or her leader when she told the leader in person


@app.post("/orders/{order_id}/absences")
def record_absence(order_id: int, body: AbsenceIn, s: DB):
    row = _run(s, production.record_absence, _order(s, order_id), body.member_id, body.start, body.days,
               body.reason, body.actor)
    return {"id": row.id, "start": row.start, "days": row.days}


@app.get("/orders/{order_id}/progress")
def order_progress(order_id: int, today: date, s: DB):
    o = _order(s, order_id)
    if o.started_on is None:
        raise HTTPException(409, "production has not started")
    return production.progress_report(s, o, today)


def _transfer_out(t: Transfer) -> dict:
    return {"id": t.id, "from": t.from_member, "to": t.to_member, "pieces": t.pieces, "status": t.status}


@app.post("/orders/{order_id}/moves")
def propose_moves(order_id: int, body: Today, s: DB):
    return [_transfer_out(t) for t in _run(s, production.propose_moves, _order(s, order_id), body.today or date.today())]


class TransferResponse(BaseModel):
    accept: bool


@app.post("/transfers/{transfer_id}/respond")
def respond_transfer(transfer_id: int, body: TransferResponse, s: DB):
    t = s.get(Transfer, transfer_id)
    if t is None:
        raise HTTPException(404, "transfer not found")
    return _transfer_out(_run(s, production.respond_transfer, t, body.accept))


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
def start_call(body: CallStart, s: DB):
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


def _save_upload(order_id: int, f: UploadFile) -> str:
    suffix = Path(f.filename or "").suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(415, "photo must be jpg, png or webp")
    folder = Path(settings.upload_dir) / str(order_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}{suffix}"
    with path.open("wb") as out:
        shutil.copyfileobj(f.file, out)
    return str(path)


@app.post("/orders/{order_id}/sample")
def upload_sample(order_id: int, s: DB, actor: Annotated[str, Form()], photo: UploadFile = File()):
    o = _order(s, order_id)
    _run(s, production.set_sample, o, _save_upload(order_id, photo), actor)
    return {"sample_photo": o.sample_photo}


@app.post("/orders/{order_id}/photos")
def upload_photo(order_id: int, s: DB, member_id: Annotated[str, Form()], photo: UploadFile = File()):
    o = _order(s, order_id)
    qc = _run(s, production.add_photo, o, member_id, _save_upload(order_id, photo), quality.checker())
    return {"id": qc.id, "checker": qc.checker, "flags": qc.flags, "decision": qc.decision}


def _photo(path: str | None) -> FileResponse:
    """Serve a photo whose path came from our own database, and only from under the upload folder."""
    root = Path(settings.upload_dir).resolve()
    p = Path(path).resolve() if path else None
    if p is None or not p.is_relative_to(root) or not p.is_file():
        raise HTTPException(404, "photo not found")
    return FileResponse(p, headers={"Cache-Control": "private, no-store"})


@app.get("/orders/{order_id}/sample/photo", include_in_schema=False)
def sample_photo(order_id: int, s: DB):
    return _photo(_order(s, order_id).sample_photo)


@app.get("/quality/{check_id}/photo", include_in_schema=False)
def check_photo(check_id: int, s: DB):
    qc = s.get(QualityCheck, check_id)
    return _photo(qc.photo if qc else None)


class QualityIn(BaseModel):
    leader: str
    decision: QualityDecision
    note: str | None = None


@app.post("/quality/{check_id}/decide")
def decide_quality(check_id: int, body: QualityIn, s: DB):
    qc = s.get(QualityCheck, check_id)
    if qc is None:
        raise HTTPException(404, "check not found")
    _run(s, production.decide_quality, qc, body.leader, body.decision, body.note)
    return {"id": qc.id, "decision": qc.decision}


# ---- week 3: delivery ----

class HandoverIn(BaseModel):
    member_id: str
    handed_in: int = Field(ge=0)
    passed: int = Field(ge=0, description="pieces that passed the leader's check")
    leader: str


@app.post("/orders/{order_id}/handovers")
def handover(order_id: int, body: HandoverIn, s: DB):
    h = _run(s, delivery.record_handover, _order(s, order_id), body.member_id, body.handed_in, body.passed, body.leader)
    return {"member": h.member_id, "handed_in": h.handed_in, "passed": h.passed, "paid": h.paid}


class ReceiptIn(BaseModel):
    day: date
    sent: int = Field(ge=0)
    accepted: int = Field(ge=0, description="pieces the buyer accepted")
    tagged: dict[str, int] = Field({}, description="member -> rejects traced to her by tag")
    buyer_ref: str | None = None
    actor: str


@app.post("/orders/{order_id}/groups/{group_id}/receipt")
def receipt(order_id: int, group_id: str, body: ReceiptIn, s: DB):
    o = _order(s, order_id)
    _run(s, delivery.record_delivery, o, group_id, body.day, body.sent, body.accepted, body.tagged, body.buyer_ref, body.actor)
    return delivery.delivery_report(s, o, group_id)


class Actor(BaseModel):
    actor: str


@app.post("/orders/{order_id}/groups/{group_id}/close")
def close_delivery(order_id: int, group_id: str, body: Actor, s: DB):
    o = _order(s, order_id)
    updates = _run(s, delivery.close_delivery, o, group_id, body.actor)
    return {"order_status": o.status, "members": [u.__dict__ for u in updates]}


@app.get("/orders/{order_id}/groups/{group_id}/delivery")
def delivery_report(order_id: int, group_id: str, s: DB):
    return delivery.delivery_report(s, _order(s, order_id), group_id)


class PayoutIn(BaseModel):
    leader: str
    fund_bp: int = Field(1000, ge=0, le=10_000, description="share kept in the group fund, after costs")


@app.post("/orders/{order_id}/groups/{group_id}/payout")
def prepare_payout(order_id: int, group_id: str, body: PayoutIn, s: DB):
    o = _order(s, order_id)
    _run(s, payouts.prepare_payout, o, group_id, body.fund_bp, body.leader)
    return payouts.payout_report(s, o, group_id)


@app.get("/orders/{order_id}/groups/{group_id}/payout")
def payout_report(order_id: int, group_id: str, s: DB):
    try:
        return payouts.payout_report(s, _order(s, order_id), group_id)
    except services.WorkflowError as e:
        raise HTTPException(404, str(e))


class LeaderIn(BaseModel):
    leader: str


@app.post("/orders/{order_id}/groups/{group_id}/payout/vote")
def open_vote(order_id: int, group_id: str, body: LeaderIn, s: DB):
    o = _order(s, order_id)
    _run(s, payouts.open_vote, o, group_id, body.leader)
    return payouts.payout_report(s, o, group_id)


def _line(s: Session, line_id: int) -> PayoutLine:
    line = s.get(PayoutLine, line_id)
    if line is None:
        raise HTTPException(404, "statement not found")
    return line


class ResolveIn(BaseModel):
    leader: str
    note: str


@app.post("/payout-lines/{line_id}/resolve")
def resolve_dispute(line_id: int, body: ResolveIn, s: DB):
    line = _line(s, line_id)
    _run(s, payouts.resolve_dispute, line, body.leader, body.note)
    return payouts.statement(line)


class PinIn(BaseModel):
    pin: str = Field(pattern=r"^\d{4}$")
    actor: str


@app.post("/members/{member_id}/pin")
def set_pin(member_id: str, body: PinIn, s: DB):
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    _run(s, payouts.set_pin, m, body.pin, body.actor)
    return {"member": m.id, "pin_set": True}


@app.post("/orders/{order_id}/groups/{group_id}/payout/release")
def release_payout(order_id: int, group_id: str, body: Actor, s: DB):
    """Pay each member (simulated payer in the prototype). Needs the group's approval."""
    o = _order(s, order_id)
    _run(s, disbursements.release, o, group_id, body.actor, payers.payer())
    return payouts.payout_report(s, o, group_id)


@app.post("/payout-lines/{line_id}/retry")
def retry_payment(line_id: int, body: Actor, s: DB):
    line = _line(s, line_id)
    _run(s, disbursements.retry, line, body.actor, payers.payer())
    return payouts.statement(line)


class AccountIn(BaseModel):
    actor: str
    upi_id: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None


@app.put("/members/{member_id}/payout-account")
def set_payout_account(member_id: str, body: AccountIn, s: DB):
    """Her leader replacing an existing account only proposes it: she confirms on a call (flow "account")."""
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    d, waiting = _run(s, disbursements.set_account, m, body.actor, body.upi_id, body.bank_account, body.ifsc)
    return {"member": m.id, "method": d.method, "to": d.masked, "pending": waiting}


class DeductionIn(BaseModel):
    actor: str  # the federation
    amount: int  # paise
    reason: str


@app.post("/orders/{order_id}/groups/{group_id}/buyer-deduction")
def buyer_deduction(order_id: int, group_id: str, body: DeductionIn, s: DB):
    """O-20: the buyer paid less for this group's pieces. Its payout is worked out again and voted again."""
    o = _order(s, order_id)
    p = _run(s, payouts.record_deduction, o, group_id, body.amount, body.reason, body.actor)
    return payouts.payout_report(s, o, group_id) if p is not None else {"group": group_id, "payout": None}


class AllowShared(BaseModel):
    actor: str  # the federation
    note: str  # what was checked, e.g. "mother and daughter, one household account"


@app.post("/members/{member_id}/shared-account/allow")
def allow_shared_account(member_id: str, body: AllowShared, s: DB):
    """X-10: one account behind two members holds their payments until the federation clears it."""
    m = s.get(Member, member_id)
    if m is None:
        raise HTTPException(404, "member not found")
    return _run(s, disbursements.allow_shared, m, body.actor, body.note)


class GroupAccountIn(BaseModel):
    actor: str
    bank_account: str
    ifsc: str


@app.put("/groups/{group_id}/payout-account")
def set_group_account(group_id: str, body: GroupAccountIn, s: DB):
    g = s.get(Group, group_id)
    if g is None:
        raise HTTPException(404, "group not found")
    d = _run(s, disbursements.set_group_account, g, body.actor, body.bank_account, body.ifsc)
    return {"group": g.id, "to": d.masked}


class BuyerPaymentIn(BaseModel):
    actor: str
    amount: int = Field(gt=0, description="paise")
    ref: str = Field(min_length=1, description="UTR or cheque number")
    day: date | None = None


@app.post("/orders/{order_id}/buyer-payments")
def record_buyer_payment(order_id: int, body: BuyerPaymentIn, s: DB):
    """Release is refused until the buyer's money for that group is recorded here."""
    o = _order(s, order_id)
    bp = _run(s, disbursements.record_buyer_payment, o, body.actor, body.amount, body.ref, body.day or date.today())
    paid = disbursements.buyer_paid(s, o.id)
    return {"order": o.id, "payment": bp.id, "amount": bp.amount, "ref": bp.ref, "paid_total": paid,
            "paid_total_inr": format_inr(paid)}


class BuyerUpdateIn(BaseModel):
    day: date
    language: Literal["en", "hi", "kn"] = "en"


@app.post("/orders/{order_id}/buyer-update")
def draft_buyer_update(order_id: int, body: BuyerUpdateIn, s: DB):
    """A progress update for the buyer, from the logged numbers. Nothing is sent: the office bearer
    reads it, edits it if she wants, and sends it herself."""
    return _run(s, buyer_update.draft, _order(s, order_id), body.day, body.language)


@app.post("/orders/{order_id}/groups/{group_id}/payout/retry-fund")
def retry_fund(order_id: int, group_id: str, body: Actor, s: DB):
    o = _order(s, order_id)
    _run(s, disbursements.retry_fund, o, group_id, body.actor, payers.payer())
    return payouts.payout_report(s, o, group_id)


class AdvanceOffer(BaseModel):
    actor: str  # the federation, as "<federation id>:<role>"
    amount: int  # paise


class AdvanceAnswer(BaseModel):
    leader: str
    accept: bool


@app.post("/orders/{order_id}/groups/{group_id}/advance")
def offer_advance(order_id: int, group_id: str, body: AdvanceOffer, s: DB):
    """Money for material before the buyer pays (D4, provisional). Nothing moves until her leader says yes."""
    o = _order(s, order_id)
    _run(s, advances.offer, o, group_id, body.amount, body.actor)
    return advances.view(s, o, group_id)


@app.post("/orders/{order_id}/groups/{group_id}/advance/answer")
def answer_advance(order_id: int, group_id: str, body: AdvanceAnswer, s: DB):
    o = _order(s, order_id)
    _run(s, advances.respond, o, group_id, body.accept, body.leader, payers.payer())
    return advances.view(s, o, group_id)


@app.post("/orders/{order_id}/groups/{group_id}/advance/retry")
def retry_advance(order_id: int, group_id: str, body: Actor, s: DB):
    o = _order(s, order_id)
    _run(s, advances.retry, o, group_id, body.actor, payers.payer())
    return advances.view(s, o, group_id)


@app.get("/calls/schedule")
def call_schedule(day: date, s: DB):
    """Every scheduled call for the day and how it went, and whom nobody reached."""
    return {"day": day, "calls": scheduler.jobs_for(s, day),
            "unreached": [{"member": j.member_id, "order": j.order_id, "flow": j.flow, "attempts": j.attempt}
                          for j in scheduler.gave_up(s, day)]}


# ---- real phone calls (Exotel) ----

class DialIn(CallStart):
    to: str | None = None  # ring this test phone instead of the member's number (must be allowlisted)


@app.post("/calls/dial")
def dial(body: DialIn, s: DB):
    try:
        call = telephony.place_call(s, body.flow, body.member_id, body.order_id, body.day or date.today(), body.ref_id, body.to)
    except services.WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    except exotel.TelephonyError as e:
        s.rollback()
        raise HTTPException(502, str(e))
    return {"call": call.id, "exotel_sid": call.provider_sid, "dialled": call.dialled}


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
