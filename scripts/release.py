"""Release an approved payout to each member, as the federation's office bearer (simulated payer).
Prints each member's masked result. Optionally fix one member's account and retry her payment.

  uv run python scripts/release.py 1 SIM-SHG-03
  uv run python scripts/release.py 1 SIM-SHG-03 --fix SIM-SHG-03-M05 --upi rekha.k@okaxis
  uv run python scripts/release.py 1 SIM-SHG-03 --fix SIM-SHG-03-M05 --bank 000100289877623 --ifsc SBIN0008752
"""

import argparse

from sqlalchemy import select

from paaludar import disbursements, payers
from paaludar.core.money import format_inr
from paaludar.db import SessionLocal
from paaludar.models import Group, Member, Order, Payout, PayoutStatus
from paaludar.services import WorkflowError


def show(p: Payout) -> None:
    for ln in p.lines:
        d = disbursements.paid_view(ln)
        got = "-" if d is None else f"{d['status']} to {d['method']} {d['to']}" + (f" ({d['reason']})" if d["reason"] else "")
        print(f"  {ln.member_id}: Rs {format_inr(ln.share)}  {got}")
    print(f"payout {p.status}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("order", type=int)
    ap.add_argument("group")
    ap.add_argument("--fix", metavar="MEMBER", help="set this member's account (as her leader), then retry her payment")
    ap.add_argument("--upi")
    ap.add_argument("--bank")
    ap.add_argument("--ifsc")
    args = ap.parse_args()
    with SessionLocal() as s:
        order = s.get(Order, args.order)
        group = s.get(Group, args.group)
        if order is None or group is None:
            raise SystemExit("error: unknown order or group")
        actor, payer = f"{group.federation_id}:office-bearer", payers.payer()
        p = s.scalars(select(Payout).where(Payout.order_id == order.id, Payout.group_id == group.id)).first()
        if p is None:
            raise SystemExit("error: payout not prepared")
        try:
            if args.fix:
                m = s.get(Member, args.fix)
                if m is None:
                    raise SystemExit("error: unknown member")
                d = disbursements.set_account(s, m, group.leader_id, args.upi, args.bank, args.ifsc)
                print(f"{m.id}: now paid to {d.method} {d.masked}")
                disbursements.retry(s, next(ln for ln in p.lines if ln.member_id == m.id), actor, payer)
            elif p.status != PayoutStatus.PAID:
                disbursements.release(s, order, group.id, actor, payer)
            s.commit()
        except WorkflowError as e:
            s.rollback()
            raise SystemExit(f"error: {e}")
        show(p)
