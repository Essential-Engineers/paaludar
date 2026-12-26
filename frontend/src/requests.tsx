// Buyers' requests: the list, one request with its capacity check and terms, the order sheet and samples
// for the federation and for a leader, and the platform admin's federations.

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, post, send } from "./api";
import { useApp } from "./appContext";
import { capital, inr, n, plural, RUPEES, rupeeValue, shortDate, toPaise, todayIndia } from "./format";
import type { Brief, BuyerRequest, FederationRow, Sheet } from "./types";
import { Chip, Facts, Field, useUi } from "./ui";

interface List { open: boolean; simulated: boolean; requests: BuyerRequest[] }

/** Load something, and again on demand. Null until it arrives. */
function useLoaded<T>(path: string | null, version = 0) {
  const ui = useUi();
  const [state, setState] = useState<{ path: string; value: T } | null>(null);
  const [turn, setTurn] = useState(0);
  const again = useCallback(() => setTurn((x) => x + 1), []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    api<T>(path).then((value) => live && setState({ path, value }), (e: Error) => live && ui.toast(e.message, true));
    return () => { live = false; };
  }, [path, turn, version, ui]);
  return [state && state.path === path ? state.value : null, again] as const;
}

const STATUS: Record<string, { text: string; tone?: "good" | "bad" | "yours" }> = {
  new: { text: "New", tone: "yours" }, offered: { text: "Waiting for the buyer" }, agreed: { text: "Agreed, deposit due", tone: "yours" },
  ordered: { text: "Order confirmed", tone: "good" }, declined: { text: "Declined" }, cancelled: { text: "Cancelled by the buyer" },
};
const who = (r: BuyerRequest) => r.organisation || r.contact || "Details removed";

/** On the home page: requests that need an answer. */
export function RequestsWaiting({ version }: { version: number }) {
  const app = useApp();
  const [list] = useLoaded<List>("/requests", version);
  const fresh = list?.requests.filter((r) => r.status === "new") ?? [], due = list?.requests.filter((r) => r.status === "agreed") ?? [];
  if (!fresh.length && !due.length) return null;
  const what = [fresh.length && `${plural(fresh.length, "new request")} from ${fresh.length === 1 ? "a buyer" : "buyers"}`, due.length && `${plural(due.length, "deposit")} to record`]
    .filter(Boolean).join(", and ");
  return (
    <section className="job" aria-label="Buyers' requests" style={{ marginBottom: 28 }}>
      <span className="what"><b>{capital(what)}</b><span>{[...fresh, ...due].slice(0, 3).map((r) => `${n(r.quantity)} ${r.product}, ${who(r)}`).join("; ")}</span></span>
      <button className="btn small" onClick={() => app.go("requests")}>See requests</button>
    </section>
  );
}

export function RequestsPage() {
  const app = useApp(), admin = app.me.user.role === "admin";
  const [open, setOpen] = useState<number | null>(null);
  const [list, again] = useLoaded<List>("/requests");
  if (open !== null) return <RequestPage id={open} simulated={!!list?.simulated} back={() => { setOpen(null); again(); }} />;
  if (!list) return <p className="empty soft">Loading</p>;
  const rank = (r: BuyerRequest) => (r.status === "new" ? 0 : r.status === "agreed" ? 1 : r.status === "offered" ? 2 : 3);
  const shown = [...list.requests].sort((a, b) => rank(a) - rank(b) || b.id - a.id);
  return (
    <div className="page-col">
      <div className="page-head">
        <h1>Requests from buyers</h1>
        <p className="soft">A request is not an order. Check it, phone the buyer, then send terms. It becomes an order when the buyer has agreed and their deposit is in the federation's account.</p>
        {!list.open && <p className="cost-line low">The public form is closed, so no new requests come in.{admin ? " Open it under Federations." : ""}</p>}
        {!admin && <Pause />}
      </div>
      {!shown.length ? <p className="soft">No requests yet.</p> : (
        <ul className="rows big-rows">{shown.map((r) => (
          <li key={r.id}>
            <span><b>{n(r.quantity)} {r.product}</b> <Chip tone={STATUS[r.status]?.tone}>{STATUS[r.status]?.text ?? r.status}</Chip>
              {r.slow && <> <Chip tone="bad">Waiting over 3 days</Chip></>}{admin && !r.federation_id && <> <Chip tone="bad">No federation</Chip></>}
              <span className="soft" style={{ display: "block" }}>{who(r)}, {r.district}. Needed by {shortDate(r.due)}.</span></span>
            <button className="btn small" onClick={() => setOpen(r.id)} aria-label={`Open the request for ${n(r.quantity)} ${r.product} from ${who(r)}`}>Open</button>
          </li>
        ))}</ul>
      )}
    </div>
  );
}

/** The office bearer can stop new requests for a while. */
function Pause() {
  const app = useApp(), ui = useUi(), id = app.me.user.federation?.id;
  const [feds, again] = useLoaded<FederationRow[]>("/federations/details");
  const f = feds?.find((x) => x.id === id);
  if (!f) return null;
  if (!f.listed) return <p className="soft">Buyers can't find your federation yet. The platform admin lists it once you agree.</p>;
  const flip = () => post(`/federations/${encodeURIComponent(f.id)}/pause`, { on: !f.paused }).then(() => { ui.toast(f.paused ? "Buyers can find you again" : "Paused: buyers can't find you for now"); again(); }, (e: Error) => ui.toast(e.message, true));
  return <div className="btns"><button className="btn small" onClick={flip}>{f.paused ? "Take new requests again" : "Pause new requests"}</button></div>;
}

const lines = (x: string) => x.split("\n").map((v) => v.trim()).filter(Boolean);
const pairs = (x: string) => Object.fromEntries(lines(x).map((v) => {
  const i = v.indexOf(":");
  if (i < 1) throw new Error(`Write each detail as "Size: 14 x 16 inch". This line has no name: ${v}`);
  return [v.slice(0, i).trim(), v.slice(i + 1).trim()];
}));

/** The terms, with the cost worked out as she types. */
function OfferFields({ r }: { r: BuyerRequest }) {
  const last = r.offers[r.offers.length - 1], s = last?.sheet, rate = r.check?.pieces_a_day ?? 0;
  const [x, setX] = useState({ quantity: String(s?.quantity ?? r.quantity), price: s?.price ? rupeeValue(s.price) : r.target_price ? rupeeValue(r.target_price) : "",
    material: last ? rupeeValue(last.material) : "", overhead: last ? rupeeValue(last.overhead) : "", wage: last ? rupeeValue(last.wage) : "400" });
  const on = (k: keyof typeof x) => ({ value: x[k], onChange: (e: { target: { value: string } }) => setX({ ...x, [k]: e.target.value }) });
  const q = +x.quantity || 0, price = toPaise(x.price), ready = q > 0 && price > 0 && x.material !== "" && rate > 0;
  const labour = rate ? Math.ceil(toPaise(x.wage) / rate) : 0, other = q ? Math.ceil(toPaise(x.overhead || "0") / q) : 0, cost = toPaise(x.material || "0") + labour + other;
  const short = r.check && q > r.check.total;
  return <>
    <Field full label="Product"><input name="product" required maxLength={80} defaultValue={s?.product ?? r.product} /></Field>
    <Field label="Pieces"><input name="quantity" type="number" min={1} required {...on("quantity")} /></Field>
    <Field label="Delivered by"><input name="due" type="date" required min={todayIndia()} defaultValue={s?.due ?? r.due} /></Field>
    <Field label="Price each to the buyer (₹)"><input name="price" {...RUPEES} {...on("price")} /></Field>
    <Field label="Material for each (₹)"><input name="material" {...RUPEES} {...on("material")} /></Field>
    <Field label="Transport, samples and other costs, whole order (₹)"><input name="overhead" {...RUPEES} required={false} {...on("overhead")} /></Field>
    <Field label="A day's wage (₹)"><input name="wage" {...RUPEES} {...on("wage")} /></Field>
    <p className={`cost-line full${ready && price < cost * 1.1 || short ? " low" : ""}`} aria-live="polite">
      {ready ? <>It costs about <b>{inr(cost)}</b> each: material {inr(toPaise(x.material))}, labour {inr(labour)} at {n(rate)} a day, other {inr(other)}. {price < cost ? <b>You would lose {inr(cost - price)} on every piece.</b>
        : price < cost * 1.1 ? "That leaves less than the usual 10% margin." : `The price leaves ${inr(price - cost)} each.`} Order value {inr(price * q)}.</> : "Enter the price and material to see what each piece costs you."}
      {short && <b> The groups can make about {n(r.check!.total)} by the buyer's date, fewer than this.</b>}
    </p>
    <Field full label={'Details, one on each line, like "Size: 14 x 16 inch"'}><textarea name="details" rows={5} defaultValue={Object.entries(s?.details ?? r.details).map(([k, v]) => `${k}: ${v}`).join("\n")} /></Field>
    <Field label="It must have, one on each line"><textarea name="must" rows={3} defaultValue={s?.must.join("\n")} /></Field>
    <Field label="The buyer may reject a piece if, one on each line"><textarea name="reject" rows={3} defaultValue={s?.reject.join("\n")} /></Field>
    <Field full label={<>Still to settle, one on each line <span className="note">The buyer can't agree while anything is left here.</span></>}><textarea name="open" rows={2} defaultValue={s?.open?.join("\n")} /></Field>
    <h3>Terms</h3>
    <Field label="Deposit (%)"><input name="deposit" type="number" min={0} max={100} required defaultValue={(s?.deposit_bp ?? 4000) / 100} /></Field>
    <Field label="Rest due, days after accepting"><input name="balance_days" type="number" min={0} max={90} required defaultValue={s?.balance_days ?? 7} /></Field>
    <Field label="Transport"><select name="transport" defaultValue={s?.transport ?? "included"}><option value="included">Included in the price</option><option value="buyer">Buyer arranges and pays</option></select></Field>
    <Field label="Sending samples"><select name="samples" defaultValue={s?.samples ?? "included"}><option value="included">Included in the price</option><option value="buyer">Buyer pays for sending</option></select></Field>
    <Field label="Rounds of samples"><input name="sample_rounds" type="number" min={1} max={5} required defaultValue={s?.sample_rounds ?? 2} /></Field>
    <Field label="Days to report faulty pieces"><input name="defect_days" type="number" min={1} max={60} required defaultValue={s?.defect_days ?? 7} /></Field>
    <Field label="Tax, as the buyer should read it"><input name="tax" maxLength={200} defaultValue={s?.tax ?? ""} placeholder="None added" /></Field>
    <Field label="Who to call about a problem"><input name="help" maxLength={200} defaultValue={s?.help ?? ""} placeholder="Name and phone number" /></Field>
  </>;
}

function RequestPage({ id, back, simulated }: { id: number; back: () => void; simulated: boolean }) {
  const app = useApp(), ui = useUi(), url = `/requests/${id}`, ob = app.me.user.role === "office_bearer";
  const [r, again] = useLoaded<BuyerRequest>(url);
  if (!r) return <p className="empty soft">Loading</p>;
  const s = r.status, offer = r.offers[r.offers.length - 1], c = r.check;
  const live = ["new", "offered", "agreed"].includes(s);

  const called = () => ui.ask({
    title: `Phone ${r.contact}`, sub: <>Call <a href={`tel:${r.phone}`}>{r.phone}</a>. This call is how you know the buyer is real, so don't skip it.</>,
    fields: <>
      <ul className="plain-list"><li>Is this their request, and who decides?</li><li>Size, material, colour, printing and packing</li><li>What would make them reject a piece?</li>
        <li>Price, delivery date and place</li><li>The deposit, and when they pay the rest</li><li>The sample: in hand or by photo</li></ul>
      <Field label="What you agreed on the call"><textarea name="text" rows={4} maxLength={1000} required defaultValue={r.call_note ?? ""} /></Field>
    </>,
    submit: "Record the call", done: "Call recorded", after: again, onSubmit: (x) => post(`${url}/call`, { text: x.text }),
  });
  const terms = () => ui.ask({
    title: offer ? "Send new terms" : "Send terms to the buyer", wide: true,
    sub: `The buyer reads this on their private page and agrees to exactly this version, within 7 days.${s === "agreed" ? " They must agree again, because this replaces what they agreed to." : ""} Your costs are never shown to them.`,
    fields: <OfferFields r={r} />, submit: "Send terms", done: "Terms are on the buyer's page", after: again,
    onSubmit: (x) => post(`${url}/offer`, {
      sheet: { product: x.product, quantity: +x.quantity, price: toPaise(x.price), due: x.due, details: pairs(x.details), must: lines(x.must), reject: lines(x.reject), open: lines(x.open),
        deposit_bp: Math.round(+x.deposit * 100), balance_days: +x.balance_days, transport: x.transport, samples: x.samples, sample_rounds: +x.sample_rounds, defect_days: +x.defect_days, tax: x.tax, help: x.help },
      material_per_piece: toPaise(x.material), overhead_total: toPaise(x.overhead || "0"), daily_wage: toPaise(x.wage) }),
  });
  const decline = () => ui.ask({
    title: "Decline this request", sub: "The buyer reads your reason and can ask another federation.",
    fields: <Field label="Reason, in a sentence"><textarea name="text" rows={3} maxLength={300} required placeholder="Our groups are full until February." /></Field>,
    submit: "Decline request", done: "Declined", after: again, onSubmit: (x) => post(`${url}/decline`, { text: x.text }),
  });
  const spam = () => ui.ask({
    title: "Mark as spam?", sub: "It disappears from your list, and this number can't send another request for 30 days.",
    submit: "Mark as spam", done: "Marked as spam", after: back, onSubmit: () => post(`${url}/spam`),
  });
  const deposit = () => ui.ask({
    title: "Record the deposit", sub: simulated ? "Simulated: no money moves on this site. On the real site, record it only once it is in the federation's bank account."
      : "Only once you have seen it in the federation's own bank account. This makes the order.",
    fields: <><Field label="Amount received (₹)"><input name="amount" {...RUPEES} defaultValue={rupeeValue(offer.sheet.deposit!)} /></Field>
      <Field label="Bank reference"><input name="ref" required maxLength={80} placeholder="UTR number" defaultValue={simulated ? "SIMULATED-UTR-1" : ""} /></Field></>,
    submit: "Confirm the order", done: "The order is confirmed", after: again,
    onSubmit: async (x) => { await post(`${url}/confirm`, { amount: toPaise(x.amount), ref: x.ref }); await app.refresh(); },
  });
  const link = () => ui.ask({
    title: "Make a new private link for the buyer?", sub: "For a buyer who has lost their page. Their old link stops working. Send the new one only to the number you have spoken to.",
    submit: "Make a new link",
    onSubmit: async () => {
      const { path } = await post<{ path: string }>(`${url}/link`);
      window.setTimeout(() => ui.sheet("The buyer's private link", "Shown once. Anyone who has it can answer for the buyer.",
        <Field label="Send this to the buyer"><input readOnly value={location.origin + path} onFocus={(e) => e.target.select()} /></Field>), 0);
    },
  });
  const assign = () => ui.ask({
    title: "Pass this to a federation", fields: <Field label="Federation"><select name="federation_id">{app.feds.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></Field>,
    submit: "Pass it on", done: "Passed on", after: again, onSubmit: (x) => post(`${url}/assign`, { federation_id: x.federation_id }),
  });
  const openOrder = () => { app.showOrder(r.order_id!); app.go("home"); };

  const now: { title: string; why: string; yours?: boolean; btns?: ReactNode } =
    s === "new" && !r.federation_id ? { title: "No federation has this request", why: "Pass it to one that can take it, or decline it.", yours: true, btns: !ob && <button className="btn" onClick={assign}>Pass to a federation</button> }
    : s === "new" && !r.called_at ? { title: `Phone ${r.contact}`, why: "Check that the request is real and settle the details.", yours: true, btns: ob && <button className="btn" onClick={called}>Phone the buyer</button> }
    : s === "new" ? { title: "Send your terms", why: "Price, date and what the buyer can expect, in one sheet.", yours: true, btns: ob && <button className="btn" onClick={terms}>Write the terms</button> }
    : s === "offered" ? { title: offer.expired ? "The terms have expired" : "The buyer is reading your terms", why: offer.expired ? "Send them again if you can still take the order." : `Version ${offer.version}, open until ${shortDate(offer.expires_at)}.`,
        btns: ob && <button className="btn" onClick={terms}>Change the terms</button> }
    : s === "agreed" && !offer.sheet.deposit ? { title: "The buyer agreed, with no deposit", why: "Confirm it to make the order.", yours: true,
        btns: ob && <><button className="btn" onClick={() => ui.act(async () => { await post(`${url}/confirm`, { amount: 0 }); await app.refresh(); again(); }, "The order is confirmed")}>Confirm the order</button><button className="btn ghost" onClick={terms}>Change the terms</button></> }
    : s === "agreed" ? { title: `The buyer agreed. Check for their deposit of ${inr(offer.sheet.deposit!)}.`, why: "The order starts once the money is in the federation's own account.", yours: true,
        btns: ob && <><button className="btn" onClick={deposit}>Record the deposit</button><button className="btn ghost" onClick={terms}>Change the terms</button></> }
    : s === "ordered" ? { title: `This is now order #${r.order_id}`, why: "Everything from here happens on the order's own page.", btns: <button className="btn" onClick={openOrder}>Open the order</button> }
    : s === "declined" ? { title: "Declined", why: r.reason ?? "" } : { title: "The buyer cancelled", why: "Nothing more to do." };
  const mine = !!now.yours && (ob || !r.federation_id);

  return (
    <div className="home">
      <div className="page-head">
        <button className="btn quiet back" onClick={back}>All requests</button>
        <h1>{n(r.quantity)} {r.product}</h1>
        <p className="soft">{who(r)}, {r.district}. Needed by {shortDate(r.due)}.</p>
      </div>
      <div className="cols">
        <div className="col-main">
          <section className={`now ${mine ? "yours" : "theirs"}`} aria-labelledby="now-h">
            <p className="kick">{mine ? "Waiting on you" : STATUS[s]?.text}</p><h2 id="now-h">{now.title}</h2>{now.why && <p className="why">{now.why}</p>}
            {now.btns && <div className="btns">{now.btns}</div>}
          </section>
          {c && (
            <section aria-labelledby="can-h">
              <h2 id="can-h" className="section-h">{c.enough ? "Your groups can make this in time" : "Your groups can't make all of this in time"}</h2>
              <p className="soft" style={{ margin: "4px 0 12px" }}>About {n(c.total)} by {shortDate(r.due)}: {plural(c.days, "working day")}, after {c.lead_days} days for the deposit, sample and transport, and after work already accepted.
                {c.others.requests > 0 && ` You also have ${plural(c.others.requests, "other request")} open for ${n(c.others.pieces)} pieces, not counted here.`}</p>
              <div className="table-wrap"><table className="table">
                <thead><tr><th>Group</th><th className="r">Members for this work</th><th className="r">Can make</th></tr></thead>
                <tbody>{c.groups.map((g) => <tr key={g.id}><td><b>{g.name}</b>{r.preferred === g.name && <> <Chip>Buyer's wish</Chip></>}<br /><span className="soft">{g.village}{g.orders.length ? `, also on order ${g.orders.join(", ")}` : ""}</span></td>
                  <td className="r">{g.members || "None"}</td><td className="r"><b>{n(g.pieces)}</b></td></tr>)}</tbody>
              </table></div>
            </section>
          )}
          {offer && <section aria-labelledby="terms-h"><h2 id="terms-h" className="section-h">Terms, version {offer.version}{offer.agreed_at ? ", agreed" : ""}</h2><SheetView s={offer.sheet} /></section>}
        </div>
        <aside className="col-side">
          <h2 className="section-h">What the buyer asked for</h2>
          <Facts rows={[["Kind of work", r.trade_label], ["Price in mind", r.target_price && inr(r.target_price)], ...Object.entries(r.details), ["Deliver to", r.place], ["Sample", r.sample === "hand" ? "In hand" : "By photo"], ["Would like", r.preferred]]} />
          {r.photos > 0 && <div className="buyer-pics">{Array.from({ length: r.photos }, (_, i) => <img key={i} src={`${url}/photos/${i}`} alt={`Buyer's photo ${i + 1}`} />)}</div>}
          <h2 className="section-h">The buyer</h2>
          {r.phone ? <Facts rows={[["Name", r.contact], ["Organisation", r.organisation], ["Phone", <a key="p" href={`tel:${r.phone}`}>{r.phone}</a>], ["Email", r.email], ["Kind of buyer", r.kind], ["Heard of us", r.heard]]} />
            : <p className="soft">Contact details were removed because no order followed.</p>}
          {r.called_at && <p className="cost-line">Phoned on {shortDate(r.called_at)}. {r.call_note}</p>}
          <div className="stack">
            {ob && r.called_at && live && s !== "agreed" && <button className="btn small" onClick={called}>Record another call</button>}
            {ob && (live || s === "ordered") && <button className="btn small" onClick={link}>The buyer lost their link</button>}
            {live && <button className="btn small" onClick={decline}>Decline</button>}
            {s === "new" && <button className="btn small" onClick={spam}>Mark as spam</button>}
          </div>
        </aside>
      </div>
    </div>
  );
}

// ---- the order sheet ----

type Lang = "en" | "kn" | "hi";
const WORDS: Record<Lang, { product: string; pieces: string; due: string; must: string; reject: string; sample: string }> = {
  en: { product: "Product", pieces: "Pieces", due: "Deliver by", must: "Each piece must have", reject: "The buyer may reject a piece if", sample: "The sample the buyer approved" },
  kn: { product: "ಉತ್ಪನ್ನ", pieces: "ಸಂಖ್ಯೆ", due: "ತಲುಪಿಸಬೇಕಾದ ದಿನ", must: "ಪ್ರತಿಯೊಂದರಲ್ಲೂ ಇರಲೇಬೇಕು", reject: "ಹೀಗಿದ್ದರೆ ಖರೀದಿದಾರರು ತಿರಸ್ಕರಿಸಬಹುದು", sample: "ಖರೀದಿದಾರರು ಒಪ್ಪಿದ ಮಾದರಿ" },
  hi: { product: "सामान", pieces: "संख्या", due: "पहुँचाने की तारीख", must: "हर पीस में होना ज़रूरी है", reject: "इन कारणों से खरीदार पीस लौटा सकता है", sample: "खरीदार का मंज़ूर किया नमूना" },
};

function SheetView({ s, lang = "en" }: { s: Sheet; lang?: Lang }) {
  const w = WORDS[lang];
  return (
    <div className="sheet" lang={lang}>
      <Facts rows={[[w.product, s.product], [w.pieces, n(s.quantity)], [w.due, new Date(s.due + "T12:00:00").toLocaleDateString(`${lang}-IN`, { day: "numeric", month: "long" })], ...Object.entries(s.details),
        ["Price each", s.price && inr(s.price)], ["Order value", s.total && inr(s.total)], ["Tax", s.tax], ["Deposit", s.deposit ? `${inr(s.deposit)} (${s.deposit_bp! / 100}%)` : null],
        ["Rest due", s.balance_days != null && `${plural(s.balance_days, "day")} after accepting`], ["Transport", s.transport && (s.transport === "included" ? "In the price" : "Buyer arranges")],
        ["Rounds of samples", s.sample_rounds], ["Report faults within", s.defect_days && plural(s.defect_days, "day")]]} />
      {s.must.length > 0 && <><h3>{w.must}</h3><ul className="plain-list">{s.must.map((x) => <li key={x}>{x}</li>)}</ul></>}
      {s.reject.length > 0 && <><h3>{w.reject}</h3><ul className="plain-list">{s.reject.map((x) => <li key={x}>{x}</li>)}</ul></>}
      {!!s.open?.length && <><h3>Still to settle</h3><ul className="plain-list">{s.open.map((x) => <li key={x}>{x}</li>)}</ul></>}
    </div>
  );
}

/** The photos the buyer sent with the request, large when tapped. */
function BuyerPhotos({ orderId, count }: { orderId: number; count: number }) {
  if (!count) return null;
  return <><h3>Photos from the buyer</h3><div className="buyer-pics">{Array.from({ length: count }, (_, i) => {
    const src = `/orders/${orderId}/buyer-photos/${i}`;
    return <a key={i} href={src} target="_blank" rel="noreferrer"><img src={src} alt={`Buyer's photo ${i + 1}`} loading="lazy" /></a>;
  })}</div></>;
}

export function SheetOnly({ orderId }: { orderId: number }) {
  const [b] = useLoaded<Brief>(`/orders/${orderId}/sheet`);
  return b ? <><SheetView s={b.sheet} /><BuyerPhotos orderId={orderId} count={b.photos} /></> : <p className="soft">Loading</p>;
}

/** The federation's side of the sample: the buyer's approval, then a copy for each group. */
export function FederationBrief({ orderId, ro }: { orderId: number; ro: boolean }) {
  const ui = useUi(), url = `/orders/${orderId}`;
  const [b, again] = useLoaded<Brief>(`${url}/sheet`);
  if (!b?.request) return null;
  const last = b.rounds[b.rounds.length - 1], ok = last?.approved;
  const reload = () => { again(); ui.reload(); };
  const sample = () => ui.ask({
    title: last ? `Send sample ${last.round + 1}` : "Send the first sample",
    sub: `One of the chosen groups makes it. The buyer asked to see it ${b.sample_by === "hand" ? "in hand" : "by photo"}. Every group will work from the one they approve.`,
    fields: <>
      <Field label="Photo of the sample"><input name="photo" type="file" accept="image/jpeg,image/png,image/webp" required /></Field>
      <Field label="How the buyer sees it"><select name="by_hand" defaultValue={String(b.sample_by === "hand")}><option value="true">Sent to them</option><option value="false">By this photo only</option></select></Field>
      <Field label="Note to the buyer (optional)"><input name="note" maxLength={300} placeholder="Sent by courier today" /></Field>
    </>,
    submit: "Send sample", done: "The buyer can answer on their page", after: again,
    onSubmit: (_x, fd) => send(`${url}/rounds`, fd),
  });
  const usedUp = !!last && last.approved === false && b.rounds.length >= b.allowed;
  const extra = () => ui.ask({
    title: "Ask the buyer for another sample round",
    sub: `The terms allow ${b.allowed} samples and they are used up. The buyer must agree on their page before you send another.`,
    fields: <Field label="What the buyer should know"><textarea name="text" rows={3} maxLength={500} required placeholder="We can send one more. You pay the courier, and delivery moves by a week." /></Field>,
    submit: "Ask the buyer", done: "The buyer can answer on their page", after: again, onSubmit: (x) => post(`${url}/extra-sample`, { text: x.text }),
  });
  const answer = (g: Brief["groups"][number]) => ui.ask({
    title: `${g.name} asks`, sub: g.question, fields: <Field label="Your answer"><textarea name="text" rows={3} maxLength={500} required /></Field>,
    submit: "Send answer", done: "Answered", after: again, onSubmit: (x) => post(`${url}/groups/${encodeURIComponent(g.id)}/answer`, { text: x.text }),
  });
  return (
    <section className="yours-box" aria-labelledby="brief-h">
      <h2 id="brief-h" className="section-h">{ok ? "Give each group its copy of the sample" : last && last.approved === null ? "The buyer is checking the sample" : last ? "The buyer asked for changes" : "Send the buyer a sample"}</h2>
      {last && <div className="cols" style={{ gap: 18 }}><img className="sample" style={{ maxHeight: 180 }} src={`${url}/rounds/${last.round}/photo`} alt={`Sample ${last.round}`} />
        <p style={{ flex: "1 1 220px" }}>Sample {last.round}, sent on {shortDate(last.sent_at)}{last.by_hand ? "" : " by photo"}. {ok ? "Approved by the buyer. Check each copy against it, and keep one safe for later." : last.answer ? <b>{last.answer}</b> : "Work starts once they approve it."}</p></div>}
      {!last && <p>One group makes it before any bulk work, so everyone sees what the buyer really wants.</p>}
      {!ro && !ok && (!last || last.approved === false) && (usedUp
        ? b.extra_ask ? <p className="cost-line">You asked the buyer to agree to another sample: {b.extra_ask} <b>No answer yet.</b></p>
          : <><p>The {b.allowed} samples in the terms are used up.</p><div className="btns"><button className="btn ink" onClick={extra}>Ask for another round</button></div></>
        : <div className="btns"><button className="btn ink" onClick={sample}>Send a sample</button></div>)}
      {ok && <ul className="rows">{b.groups.map((g) => (
        <li key={g.id}><span><b>{g.name}</b> <span className="soft">{g.question && !g.answer ? `asks: ${g.question}` : g.understood_at ? "has understood the order" : g.received_at ? "has the sample" : g.sent_at ? "sample on its way" : "no copy yet"}</span></span>
          {!ro && !g.sent_at && <button className="btn small" onClick={() => post(`${url}/groups/${encodeURIComponent(g.id)}/copy-sent`).then(reload, (e: Error) => ui.toast(e.message, true))}>Copy sent</button>}
          {!ro && g.question && !g.answer && <button className="btn small" onClick={() => answer(g)}>Answer</button>}
          {g.understood_at && <Chip tone="good">Understood</Chip>}</li>
      ))}</ul>}
    </section>
  );
}

/** What the leader needs to know, in her language, and her word that she has understood it. */
export function LeaderBrief({ orderId, groupId, waiting }: { orderId: number; groupId: string; waiting: boolean }) {
  const ui = useUi(), url = `/orders/${orderId}/groups/${encodeURIComponent(groupId)}`;
  const [b, again] = useLoaded<Brief>(`${url}/sheet`);
  const [lang, setLang] = useState<Lang>("en");
  if (!b) return null;
  const g = b.groups[0], s = b.sheet, ok = b.rounds.find((r) => r.approved);
  if (!b.request && !b.photos && !ok && !Object.keys(s.details).length) return null;
  const step = (path: string, done: string) => post(`${url}/${path}`).then(() => { ui.toast(done); again(); ui.reload(); }, (e: Error) => ui.toast(e.message, true));
  const ask = () => ui.ask({
    title: "Ask the federation", fields: <Field label="What is unclear?"><textarea name="text" rows={3} maxLength={500} required /></Field>,
    submit: "Send question", done: "Question sent", after: again, onSubmit: (x) => post(`${url}/question`, { text: x.text }),
  });
  const body = <>
    <div className="langs" role="group" aria-label="Language of the headings">{([["en", "English"], ["kn", "ಕನ್ನಡ"], ["hi", "हिन्दी"]] as [Lang, string][]).map(([k, t]) => <button key={k} lang={k} aria-pressed={lang === k} onClick={() => setLang(k)}>{t}</button>)}</div>
    <SheetView s={s} lang={lang} />
    <BuyerPhotos orderId={orderId} count={b.photos} />
    {ok && <figure style={{ margin: 0 }}><img className="sample" src={`/orders/${orderId}/sample/photo`} alt={WORDS.en.sample} /><figcaption className="soft" lang={lang}>{WORDS[lang].sample}</figcaption></figure>}
    {g?.question && <p className="cost-line">You asked: {g.question} <b>{g.answer ? `Answer: ${g.answer}` : "Waiting for the federation."}</b></p>}
  </>;
  if (!waiting || !g?.sent_at) return <details className="more"><summary>What the buyer wants</summary>{body}</details>;
  return (
    <section className="yours-box" aria-labelledby="want-h">
      <h2 id="want-h" className="section-h">What the buyer wants</h2>
      {body}
      <div className="btns">
        {!g.received_at ? <button className="btn ink" onClick={() => step("copy-received", "Noted: your group has its sample")}>Our sample has arrived</button>
          : <button className="btn ink" disabled={!!g.question && !g.answer} onClick={() => step("understood", "Thank you. You can split the work now")}>We have understood</button>}
        <button className="btn" onClick={ask}>Ask a question</button>
      </div>
    </section>
  );
}

// ---- the platform admin's federations ----

function WhereFields({ states, f }: { states: string[]; f?: FederationRow }) {
  return <>
    <Field label="State"><select name="state" required defaultValue={f?.state ?? "Karnataka"}>{states.map((x) => <option key={x}>{x}</option>)}</select></Field>
    <Field label="District"><input name="district" required maxLength={60} defaultValue={f?.district ?? ""} /></Field>
    <Field full label="Other districts it delivers to, with commas between"><input name="serves" maxLength={600} defaultValue={f?.serves.join(", ")} /></Field>
  </>;
}
const where = (x: Record<string, string>) => ({ state: x.state, district: x.district.trim(), serves: x.serves.split(",").map((v) => v.trim()).filter(Boolean) });

export function FederationsPage() {
  const app = useApp(), ui = useUi();
  const [feds, again] = useLoaded<FederationRow[]>("/federations/details");
  const [form, formAgain] = useLoaded<{ open: boolean; states: string[] }>("/request/form");
  if (!feds || !form) return <p className="empty soft">Loading</p>;
  const add = () => ui.ask({
    title: "Add a federation", wide: true, sub: "With its first office bearer, who then adds the SHGs. Buyers don't see it until you list it.",
    fields: <>
      <Field label="Federation's LokOS ID"><input name="id" required maxLength={40} autoComplete="off" /></Field>
      <Field label="Name"><input name="name" required maxLength={100} autoComplete="off" /></Field>
      <WhereFields states={form.states} />
      <h3>Its first office bearer</h3>
      <Field label="Name"><input name="bearer_name" required maxLength={80} autoComplete="off" /></Field>
      <Field label="Phone number"><input name="bearer_phone" type="tel" inputMode="tel" required autoComplete="off" /></Field>
      <Field full label="Temporary password, 8 characters or more"><input name="bearer_password" minLength={8} required autoComplete="off" /></Field>
    </>,
    submit: "Add federation", done: "Added. Give the office bearer their temporary password in person or on a call.", after: again,
    onSubmit: async (x) => {
      await post("/federations", { id: x.id, name: x.name, ...where(x), bearer_name: x.bearer_name, bearer_phone: x.bearer_phone, bearer_password: x.bearer_password });
      await app.refresh();
      window.dispatchEvent(new Event("paaludar:accounts"));
    },
  });
  const listing = (f: FederationRow) => ui.ask({
    title: f.name, sub: "Buyers see its name, district, groups, villages and kinds of work.",
    fields: <>
      <WhereFields states={form.states} f={f} />
      <label className="consent"><input type="checkbox" name="listed" value="yes" defaultChecked={f.listed} /><span>Show it to buyers. The federation has agreed to be listed.</span></label>
    </>,
    submit: "Save", done: "Saved", after: again, onSubmit: (x) => post(`/federations/${encodeURIComponent(f.id)}/listing`, { ...where(x), listed: x.listed === "yes" }),
  });
  const flip = () => ui.ask({
    title: form.open ? "Close the public form?" : "Open the public form?",
    sub: form.open ? "Nobody can send a new request. Requests already sent carry on." : "Anyone can then send a request from the home page. Open it only when someone is ready to answer.",
    submit: form.open ? "Close the form" : "Open the form", done: form.open ? "The form is closed" : "The form is open", after: formAgain, onSubmit: () => post("/requests-form", { on: !form.open }),
  });
  return (
    <div className="page-col">
      <div className="page-head">
        <h1>Federations</h1>
        <p className="soft">Who runs orders on Paaludar, and which of them buyers can find.</p>
        <div className="btns"><button className="btn ink" onClick={add}>Add a federation</button></div>
      </div>
      <div className="job"><span className="what"><b>The buyers' form is {form.open ? "open" : "closed"}</b><span>{form.open ? "Anyone can send a request." : "The home page doesn't mention it."}</span></span><button className="btn small" onClick={flip}>{form.open ? "Close it" : "Open it"}</button></div>
      {!feds.length ? <p className="soft">No federations yet.</p> : (
        <ul className="rows big-rows">{feds.map((f) => (
          <li key={f.id}>
            <span><b>{f.name}</b> {!f.listed ? <Chip>Not listed</Chip> : f.paused ? <Chip tone="bad">Paused by the federation</Chip> : <Chip tone="good">Buyers can find it</Chip>}
              <span className="soft" style={{ display: "block" }}>{f.district ? `${f.district}, ${f.state}` : "No district yet"}. {plural(f.groups, "group")}, {plural(f.members, "member")}.</span></span>
            <button className="btn small" onClick={() => listing(f)} aria-label={`Area and listing of ${f.name}`}>Area and listing</button>
          </li>
        ))}</ul>
      )}
    </div>
  );
}
