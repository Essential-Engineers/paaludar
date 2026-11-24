from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services
from ..core.money import format_inr
from ..db import get_session
from ..models import Assignment, Group, Order

app = FastAPI(title="Paaludar", description="Bulk orders for SHG federations. Money in integer paise.")
DB = Annotated[Session, Depends(get_session)]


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


@app.get("/groups")
def groups(s: DB):
    return [{"id": g.id, "name": g.name, "village": g.village, "leader": g.leader_id, "members": len(g.members)}
            for g in s.scalars(select(Group).order_by(Group.id))]


@app.get("/ledger/verify")
def verify(s: DB):
    n, bad = services.verify_log(s)
    return {"entries": n, "intact": bad is None, "first_bad_seq": bad}
