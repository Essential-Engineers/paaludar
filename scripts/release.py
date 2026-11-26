"""Release an approved payout to each member and the group fund, as the federation's office bearer
(simulated payer). Prints each masked result. Release is refused until the buyer's payment covers
this group, so record it first with --buyer-pays.

  uv run python scripts/release.py 1 SIM-SHG-03                        # refused: the buyer has not paid
  uv run python scripts/release.py 1 SIM-SHG-03 --buyer-pays UTR0001   # record this group's money, release
  uv run python scripts/release.py 1 SIM-SHG-03 --fix SIM-SHG-03-M05 --upi rekha.k@okaxis
  uv run python scripts/release.py 1 SIM-SHG-03 --confirm SIM-SHG-03-M05

--fix is her leader replacing her account: it waits for her. She confirms on a call after her PIN
(scripts/dial.py account <member> <order> --to <phone>), or --confirm stands in for that call. Either
way her failed payment is then retried to the confirmed account.
"""

import argparse
from datetime import date

from sqlalchemy import select

from paaludar import disbursements, payers
from paaludar.core.money import format_inr
from paaludar.db import SessionLocal
from paaludar.models import Group, Member, Order, Payout, PayoutStatus
from paaludar.services import WorkflowError


def show(s, p: Payout) -> None:
    for ln in p.lines:
        d = disbursements.paid_view(ln)
        got = "-" if d is None else f"{d['status']} to {d['method']} {d['to']}" + (f" ({d['reason']})" if d["reason"] else "")
        print(f"  {ln.member_id}: Rs {format_inr(ln.share)}  {got}")
    f = disbursements.fund_view(p)
    print(f"  group fund: Rs {format_inr(p.group_fund)}  " + ("-" if f is None else f"{f['status']} to {f['to']}"))
    print(f"payout {p.status}; buyer has paid Rs {format_inr(disbursements.buyer_paid(s, p.order_id))} on the order")


def retry_member(s, p: Payout, m: Member, actor: str, payer) -> None:
    line = next(ln for ln in p.lines if ln.member_id == m.id)
    if line.disbursements and line.disbursements[-1].status == "failed":
        disbursements.retry(s, line, actor, payer)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("order", type=int)
    ap.add_argument("group")
    ap.add_argument("--buyer-pays", metavar="REF", help="record the buyer's payment for this group's accepted pieces")
    ap.add_argument("--fix", metavar="MEMBER", help="her leader proposes a new account for her")
    ap.add_argument("--upi")
    ap.add_argument("--bank")
    ap.add_argument("--ifsc")
    ap.add_argument("--confirm", metavar="MEMBER", help="she confirms the proposed account (stands in for her call)")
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
                d, waiting = disbursements.set_account(s, m, group.leader_id, args.upi, args.bank, args.ifsc)
                print(f"{m.id}: {d.method} {d.masked} " + ("waits for her confirmation" if waiting else "set"))
                if not waiting:
                    retry_member(s, p, m, actor, payer)
            elif args.confirm:
                m = s.get(Member, args.confirm)
                if m is None:
                    raise SystemExit("error: unknown member")
                d = disbursements.confirm_account(s, m, True, via="sim")
                print(f"{m.id}: confirmed {d.method} {d.masked}")
                retry_member(s, p, m, actor, payer)
            elif p.status != PayoutStatus.PAID:
                if args.buyer_pays:
                    disbursements.record_buyer_payment(s, order, actor, p.received, args.buyer_pays, date.today())
                disbursements.release(s, order, group.id, actor, payer)
            s.commit()
        except WorkflowError as e:
            s.rollback()
            raise SystemExit(f"error: {e}")
        show(s, p)
