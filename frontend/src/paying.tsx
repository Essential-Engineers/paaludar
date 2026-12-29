// Paying by hand: the federation pays each member from its own bank or UPI app, then records it here with
// the bank's reference. One full account is shown at a time, and only while its payment is waiting.

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, post } from "./api";
import { rs } from "./format";
import type { FederationView, FedGroup, HandPayment } from "./types";
import { Field, useUi, type Ui } from "./ui";

interface PayTo { id: number; amount: number; amount_inr: string; method: string; upi_id: string | null; account: string | null; ifsc: string | null }

const whose = (p: HandPayment) => p.name ?? "Group fund";

function Copy({ label, value, shown }: { label: string; value: string; shown?: string }) {
  const ui = useUi();
  return (
    <li><span>{label}<b className="pay-value" translate="no">{shown ?? value}</b></span>
      <button className="btn small" type="button" aria-label={`Copy: ${label}`} onClick={() => navigator.clipboard.writeText(value)
        .then(() => ui.toast("Copied"), () => ui.toast("Couldn't copy: select it and copy it", true))}>Copy</button></li>
  );
}

function One({ p, to, day, back, done }: { p: HandPayment; to: PayTo; day: string; back: () => void; done: () => void }) {
  const ui = useUi();
  const [how, setHow] = useState(p.method === "none" ? "cash" : p.method), [busy, setBusy] = useState(false), [failed, setFailed] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const x = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true);
    try {
      if (failed) await post(`/payments/${p.id}/unpaid`, { reason: x.reason });
      else {
        const r = await post<{ ok: boolean; locked?: boolean }>(`/payments/${p.id}/paid`, how === "cash" ? { how, day: x.day, pin: x.pin } : { how, day: x.day, ref: x.ref });
        if (!r.ok) throw new Error(r.locked ? "Her PIN is locked after wrong tries. Set a new one with her." : "That PIN is not right.");
      }
      ui.toast(failed ? "Recorded as not paid" : `Recorded: ${whose(p)} is paid`);
      done();
    } catch (err) { ui.toast((err as Error).message, true); setBusy(false); }
  };
  return (
    <form className="dlg-form" onSubmit={submit}>
      <h3>{whose(p)}</h3>
      <ul className="facts">
        <Copy label="Amount" value={(to.amount / 100).toFixed(2)} shown={rs(to.amount_inr)} />
        {to.upi_id && <Copy label="UPI ID" value={to.upi_id} />}
        {to.account && <Copy label="Account number" value={to.account} />}
        {to.ifsc && <Copy label="IFSC" value={to.ifsc} />}
      </ul>
      {p.method === "none" && <p className="soft">She has no account here, so pay her in cash.</p>}
      {failed ? <Field label="Why was it not paid?"><input name="reason" required maxLength={200} /></Field> : <>
        <Field label="How did you pay?"><select value={how} onChange={(e) => setHow(e.target.value)}>
          {p.method !== "none" && <><option value="upi">UPI</option><option value="bank">Bank transfer</option></>}
          {p.name && <option value="cash">Cash</option>}</select></Field>
        <Field label="Day paid"><input name="day" type="date" required defaultValue={day} max={day} /></Field>
        {how === "cash" ? <Field label={<>Her PIN<span className="note">She counts the money first, then keys it herself.</span></>}>
          <input name="pin" type="password" inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required autoComplete="off" /></Field>
          : <Field label={<>Bank reference (UTR)<span className="note">In your bank or UPI app, on the payment's receipt.</span></>}>
            <input name="ref" required minLength={8} maxLength={60} autoComplete="off" autoCapitalize="characters" /></Field>}
      </>}
      <div className="dlg-row">
        <button className="btn quiet" type="button" onClick={back}>Back</button>
        <button className="btn" type="button" onClick={() => setFailed(!failed)}>{failed ? "It was paid" : "It could not be paid"}</button>
        <button className="btn ink" disabled={busy}>{failed ? "Record as not paid" : "Record as paid"}</button>
      </div>
    </form>
  );
}

function PayList({ orderId, group, day }: { orderId: number; group: string; day: string }) {
  const ui = useUi();
  // Read afresh each time, never from the page behind: another office bearer may be paying too.
  const [left, setLeft] = useState<HandPayment[] | null>(null);
  const load = useCallback(() => api<FederationView>(`/dashboard/federation?order_id=${orderId}&day=${day}`)
    .then((v) => setLeft(v.groups.find((x) => x.id === group)?.payout?.to_pay ?? []), (e: Error) => ui.toast(e.message, true)), [orderId, group, day, ui]);
  useEffect(() => { void load(); }, [load]);
  const [open, setOpen] = useState<{ p: HandPayment; to: PayTo } | null>(null);
  const show = (p: HandPayment) => post<PayTo>(`/payments/${p.id}/account`).then((to) => setOpen({ p, to }), (e: Error) => ui.toast(e.message, true));
  if (open) return <One key={open.p.id} p={open.p} to={open.to} day={day} back={() => setOpen(null)} done={() => { setLeft(null); setOpen(null); void load(); ui.reload(); }} />;
  if (!left) return <p className="soft">Loading</p>;
  if (!left.length) return <p>Every payment here has been recorded.</p>;
  return (
    <ul className="rows">{left.map((p) => (
      <li key={p.id}><span><b>{whose(p)}</b>, {rs(p.amount_inr)}<span className="soft pay-to">{p.method === "none" ? "No account: cash" : p.to}</span></span>
        <button className="btn small" type="button" onClick={() => show(p)} aria-label={`Pay ${whose(p)}`}>Pay</button></li>
    ))}</ul>
  );
}

export const payByHand = (ui: Ui, g: FedGroup, orderId: number, day: string) => ui.sheet(`Pay ${g.name}`,
  "No money moves from this site. Pay each one from the federation's own bank or UPI app, then record it here.",
  <PayList orderId={orderId} group={g.id} day={day} />);

export const cameBack = (ui: Ui, p: HandPayment) => ui.ask({
  title: `${whose(p)}'s payment came back`, sub: `${rs(p.amount_inr)}, reference ${p.ref}. Only when the bank has returned the money. You can then correct the account and pay again.`,
  fields: <Field label="What the bank said"><input name="reason" required maxLength={200} /></Field>,
  submit: "Record as returned", done: "Recorded; it can be paid again",
  onSubmit: (x) => post(`/payments/${p.id}/unpaid`, { reason: x.reason }),
});
