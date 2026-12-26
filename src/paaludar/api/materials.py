"""Material for an order, and the checks on the work: see materials.py and inspection.py. Scope is the guard's (api/access.py)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import inspection, materials
from ..db import get_session
from ..models import Order
from ..services import WorkflowError
from .access import Me, act, member_in_scope
from .uploads import serve_photo

router = APIRouter(tags=["material and checks"])
DB = Annotated[Session, Depends(get_session)]
Amount = Annotated[int, Field(ge=0, le=materials.MOST)]


def _order(s: Session, order_id: int) -> Order:
    if (o := s.get(Order, order_id)) is None:
        raise HTTPException(404, "order not found")
    return o


def _run(s: Session, fn, *args):
    try:
        out = fn(s, *args)
        s.commit()
        return out
    except WorkflowError as e:
        s.rollback()
        raise HTTPException(409, str(e))


class By(BaseModel):
    actor: str | None = None  # ignored for a signed-in user: the actor is who signed in


class MaterialIn(By):
    name: str = Field(max_length=80)
    unit: str = Field(max_length=20)
    per_piece: int = Field(gt=0, le=materials.MOST, description="thousandths of a unit")
    waste_bp: int = Field(500, ge=0, le=5000)


@router.post("/orders/{order_id}/materials")
def add_material(order_id: int, body: MaterialIn, p: Me, s: DB):
    m = _run(s, materials.add, _order(s, order_id), body.name, body.unit, body.per_piece, body.waste_bp, act(p, body.actor))
    return {"id": m.id}


@router.delete("/orders/{order_id}/materials/{material_id}")
def remove_material(order_id: int, material_id: int, p: Me, s: DB):
    _run(s, materials.remove, _order(s, order_id), material_id, act(p))
    return {"ok": True}


class BuyIn(By):
    amount: Amount
    good: Amount = Field(description="what matches the approved sample")
    cost: int = Field(ge=0, le=10**12, description="paise, for the whole delivery")
    supplier: str = Field(max_length=200)


@router.post("/orders/{order_id}/materials/{material_id}/bought")
def buy_material(order_id: int, material_id: int, body: BuyIn, p: Me, s: DB):
    r = _run(s, materials.buy, _order(s, order_id), material_id, body.amount, body.good, body.cost, body.supplier, act(p, body.actor))
    return {"id": r.id}


class SendIn(By):
    amounts: dict[int, Amount] = Field(description="material -> amount")


@router.post("/orders/{order_id}/groups/{group_id}/material")
def send_material(order_id: int, group_id: str, body: SendIn, p: Me, s: DB):
    return {"ids": [r.id for r in _run(s, materials.send, _order(s, order_id), group_id, body.amounts, act(p, body.actor))]}


class ReceiveIn(By):
    good: Amount
    note: str | None = Field(None, max_length=300)


@router.post("/orders/{order_id}/material-moves/{move_id}/received")
def receive_material(order_id: int, move_id: int, body: ReceiveIn, p: Me, s: DB):
    _run(s, materials.receive, _order(s, order_id), move_id, body.good, body.note, act(p, body.actor))
    return {"ok": True}


class FaultyIn(By):
    amount: Amount
    note: str = Field(max_length=300)


@router.post("/orders/{order_id}/groups/{group_id}/material/{material_id}/faulty")
def faulty_material(order_id: int, group_id: str, material_id: int, body: FaultyIn, p: Me, s: DB):
    _run(s, materials.report_faulty, _order(s, order_id), group_id, material_id, body.amount, body.note, act(p, body.actor))
    return {"ok": True}


class HandOutIn(By):
    numbers: dict[str, Amount] = Field(description="member -> what she has in all")


@router.post("/orders/{order_id}/groups/{group_id}/material/{material_id}/hand-out")
def hand_out_material(order_id: int, group_id: str, material_id: int, body: HandOutIn, p: Me, s: DB):
    return {"handed": _run(s, materials.hand_out, _order(s, order_id), group_id, material_id, body.numbers, act(p, body.actor))}


class ReturnIn(By):
    amount: Amount


@router.post("/orders/{order_id}/groups/{group_id}/material/{material_id}/return")
def return_material(order_id: int, group_id: str, material_id: int, body: ReturnIn, p: Me, s: DB):
    _run(s, materials.give_back, _order(s, order_id), group_id, material_id, body.amount, act(p, body.actor))
    return {"ok": True}


# ---- checks on the work ----

class PiecesIn(By):
    member_id: str
    kind: Literal["first", "middle"]
    pieces: int = Field(1, ge=1, le=1_000_000)
    faulty: int = Field(0, ge=0, le=1_000_000)
    note: str | None = Field(None, max_length=500)


@router.post("/orders/{order_id}/checks")
def check_pieces(order_id: int, body: PiecesIn, p: Me, s: DB):
    member_in_scope(s, p, body.member_id)
    q = _run(s, inspection.check_pieces, _order(s, order_id), body.member_id, body.kind, body.pieces, body.faulty, body.note, act(p, body.actor))
    return {"id": q.id, "decision": q.decision}


class DispatchIn(By):
    looked_at: int = Field(ge=1, le=1_000_000)
    faulty: dict[str, Amount] = Field({}, description="member -> faulty pieces, from the label on her bundle")
    note: str | None = Field(None, max_length=500)


@router.post("/orders/{order_id}/groups/{group_id}/dispatch-check")
def check_dispatch(order_id: int, group_id: str, body: DispatchIn, p: Me, s: DB):
    c = _run(s, inspection.check_dispatch, _order(s, order_id), group_id, body.looked_at, body.faulty, body.note, act(p, body.actor))
    return {"ok": c.ok, "lot": c.lot}


@router.post("/orders/{order_id}/groups/{group_id}/dispatch-fixed")
def dispatch_fixed(order_id: int, group_id: str, body: By, p: Me, s: DB):
    _run(s, inspection.fixed, _order(s, order_id), group_id, act(p, body.actor))
    return {"ok": True}


class AnswerIn(By):
    text: str = Field(max_length=500)


@router.post("/orders/{order_id}/reports/{report_id}/answer")
def answer_report(order_id: int, report_id: int, body: AnswerIn, p: Me, s: DB):
    _run(s, inspection.answer, _order(s, order_id), report_id, body.text, act(p, body.actor))
    return {"ok": True}


@router.get("/orders/{order_id}/reports/{report_id}/photo", include_in_schema=False)
def report_photo(order_id: int, report_id: int, s: DB):
    return serve_photo(next((r.photo for r in inspection.reports(s, _order(s, order_id)) if r.id == report_id), None))
