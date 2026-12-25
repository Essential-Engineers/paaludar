// Material and checks on the work: what the office bearer buys and sends, what the leader counts and hands
// out, the pieces each of them looks at, and the buyer's reports. The rules are materials.py and inspection.py.

import { useState } from "react";
import { createPortal } from "react-dom";
import { api, post } from "./api";
import { useApp } from "./appContext";
import { inr, n, names, plural, RUPEES, shortDate, toPaise } from "./format";
import type { BuyerReport, FedGroup, FederationView, FedMaterial, LeaderMaterialItem, LeaderMember, LeaderView } from "./types";
import { Chip, Field, useUi } from "./ui";

const units = (x: number, unit: string) => plural(x, unit);
const url = (v: { order: { id: number } }) => `/orders/${v.order.id}`;

/** Faulty pieces, counted against the label on each bundle. */
function ByLabel({ bundles, name, open }: { bundles: FedGroup["bundles"]; name: string; open?: boolean }) {
  return (
    <details className="more full" open={open}>
      <summary>{name}</summary>
      <div className="table-wrap"><table className="table">
        <thead><tr><th>Label</th><th>Member</th><th className="r">Passed</th><th className="r">Faulty</th></tr></thead>
        <tbody>{bundles.map((b) => (
          <tr key={b.member}><td>{b.label}</td><td>{b.name}</td><td className="r">{n(b.passed)}</td>
            <td className="r"><input className="num-in" name={`bad:${b.member}`} type="number" min={0} max={b.passed} defaultValue={0} aria-label={`Faulty pieces of ${b.name}`} /></td></tr>
        ))}</tbody>
      </table></div>
    </details>
  );
}

const byLabel = (x: Record<string, string>) => Object.fromEntries(Object.entries(x).filter(([k, v]) => k.startsWith("bad:") && +v > 0).map(([k, v]) => [k.slice(4), +v]));

// ---- the office bearer ----

export function useMaterialActions(v: FederationView) {
  const ui = useUi(), base = url(v), m = v.material;
  return {
    list: () => ui.ask({
      title: "Add a material", sub: "What one piece takes. Paaludar works out how much to buy for every group, with the extra for expected rejects and waste.",
      fields: <>
        <Field label="Material"><input name="name" required maxLength={80} placeholder="Natural cotton canvas" /></Field>
        <Field label="Counted in"><select name="unit">{m!.units.map((u) => <option key={u} value={u}>{u}s</option>)}</select></Field>
        <Field label="For one piece"><input name="each" type="number" min={0.001} step={0.001} required placeholder="0.6" /></Field>
        <Field label="Extra for waste (%)"><input name="waste" type="number" min={0} max={50} required defaultValue={5} /></Field>
      </>,
      submit: "Add material", done: "Added to the list",
      onSubmit: (x) => post(`${base}/materials`, { name: x.name, unit: x.unit, per_piece: Math.round(+x.each * 1000), waste_bp: Math.round(+x.waste * 100) }),
    }),
    drop: (x: FedMaterial) => ui.act(() => api(`${base}/materials/${x.id}`, { method: "DELETE" }), "Taken off the list"),
    buy: (only?: FedMaterial) => {
      const x = only ?? m!.items.find((i) => i.short) ?? m!.items[0];
      ui.ask({
        title: `Record ${x.name.toLowerCase()} bought`,
        sub: `${x.to_buy ? `The order needs ${units(x.to_buy, x.unit)} more. ` : ""}Hold it against the sample the buyer approved before you accept it. What doesn't match goes back to the supplier and is not counted.`,
        fields: <>
          <Field label={`Arrived (${x.unit}s)`}><input name="amount" type="number" min={1} required defaultValue={x.to_buy || undefined} /></Field>
          <Field label="Of that, matches the sample"><input name="good" type="number" min={0} required defaultValue={x.to_buy || undefined} /></Field>
          <Field label="Paid in all (₹)"><input name="cost" {...RUPEES} /></Field>
          <Field label="From"><input name="supplier" required maxLength={200} placeholder="Supplier, or left over from another order" /></Field>
        </>,
        submit: "Record purchase",
        onSubmit: (f) => post(`${base}/materials/${x.id}/bought`, { amount: +f.amount, good: +f.good, cost: toPaise(f.cost), supplier: f.supplier }),
      });
    },
    send: (gid: string) => {
      const name = v.groups.find((g) => g.id === gid)?.name ?? gid;
      ui.ask({
        title: `Send material to ${name}`, sub: "Its leader counts what arrives. Her group can start once it has enough.",
        fields: m!.items.map((x) => {
          const g = x.groups.find((y) => y.id === gid);
          return <Field key={x.id} label={<>{x.name} ({x.unit}s)<span className="note">You have {n(x.stock)}. The group needs {n(g?.need)} in all{g?.sent ? ` and was sent ${n(g.sent)}` : ""}.</span></>}>
            <input name={`m:${x.id}`} type="number" min={0} max={x.stock} required defaultValue={Math.min(g?.suggest ?? 0, x.stock)} /></Field>;
        }),
        submit: "Record as sent", done: "Sent. The leader counts it when it arrives",
        onSubmit: (f) => post(`${base}/groups/${encodeURIComponent(gid)}/material`, { amounts: Object.fromEntries(m!.items.map((x) => [x.id, +f[`m:${x.id}`]])) }),
      });
    },
    inspect: (g: FedGroup) => {
      const d = g.dispatch!, most = Math.floor(d.look_at / 25);
      ui.ask({
        title: `Check ${g.name}'s pieces`, wide: true,
        sub: `Take at least ${plural(d.look_at, "piece")} of ${n(d.lot)} from different bundles and hold them against the sample. ${most ? `More than ${n(most)} faulty` : "Any faulty piece"}, and the whole batch goes back to the leader. Faulty ones are set aside either way.`,
        fields: <>
          <Field label="Pieces you looked at"><input name="looked" type="number" min={d.look_at} max={d.lot} required defaultValue={d.look_at} /></Field>
          <Field label="What was wrong, if anything"><input name="note" maxLength={500} /></Field>
          <ByLabel bundles={g.bundles} name="Faulty pieces, by the label on the bundle" open />
        </>,
        submit: "Record check", done: "Recorded",
        onSubmit: (x) => post(`${base}/groups/${encodeURIComponent(g.id)}/dispatch-check`, { looked_at: +x.looked, faulty: byLabel(x), note: x.note || null }),
      });
    },
    answer: (r: BuyerReport) => ui.ask({
      title: `The buyer reports ${plural(r.pieces, "faulty piece")}`,
      sub: `${r.reason}${r.label ? ` Label: ${r.label}${r.whose ? ` (${r.whose})` : ", which is not one of this order's"}.` : ""}`,
      fields: <>
        {r.photo && <img className="sample" src={`${base}/reports/${r.id}/photo`} alt="The buyer's photo of the fault" />}
        <Field label="Your answer; the buyer reads it"><textarea name="text" rows={3} maxLength={500} required /></Field>
        <p className="soft full">Answering changes no numbers. Count the faulty pieces as not accepted on the receipt, or record a deduction if the delivery is closed.</p>
      </>,
      submit: "Send answer", done: "The buyer can read it on their page",
      onSubmit: (x) => post(`${base}/reports/${r.id}/answer`, { text: x.text }),
    }),
  };
}
export type MaterialActions = ReturnType<typeof useMaterialActions>;

/** What to buy, what is in store, and what each group has. */
export function FederationMaterial({ v, a, ro }: { v: FederationView; a: MaterialActions; ro: boolean }) {
  const m = v.material;
  if (!m) return null;
  const open = m.can_buy || m.waits;
  const settled = m.items.length > 0 && m.items.every((x) => !x.short && x.groups.every((g) => !g.short && !g.coming));
  if (settled) return <details className="more"><summary>Material: every group has what it needs</summary><Material v={v} a={a} ro={ro} open={open} /></details>;
  return <section aria-labelledby="mat-h"><h2 id="mat-h" className="section-h">Material</h2><Material v={v} a={a} ro={ro} open={open} /></section>;
}

function Material({ v, a, ro, open }: { v: FederationView; a: MaterialActions; ro: boolean; open: boolean }) {
  const m = v.material!;
  return (
    <>
      <p className="soft">You buy it for every group, so all the pieces are made from the same material as the approved sample.{m.waits && " Buy it once the buyer has approved the sample."}</p>
      {!m.items.length && <p style={{ marginTop: 10 }}>Nothing listed yet.</p>}
      {m.items.map((x) => {
        const got = x.bought.reduce((t, b) => t + b.good, 0);
        return (
          <article key={x.id} className="material">
            <h3>{x.name}</h3>
            <p>{(x.per_piece / 1000).toLocaleString("en-IN", { maximumFractionDigits: 3 })} {x.unit} for each piece, with {x.waste_bp / 100}% for waste. {open && <>The order needs <b>{units(x.need, x.unit)}</b>. </>}
              {got > 0 && <>Bought {n(got)} good; {n(x.stock)} in store.</>}</p>
            {x.bought.length > 0 && <ul className="rows">{x.groups.map((g) => (
              <li key={g.id}><span><b>{g.name}</b> <span className="soft">{!g.sent ? "nothing sent yet" : `sent ${n(g.sent)}${g.coming ? `, ${n(g.coming)} on the way` : ""}, ${n(g.good)} good`}{g.returned ? `, ${n(g.returned)} sent back` : ""}{g.problem ? `. "${g.problem}"` : ""}</span></span>
                {g.short > 0 ? (!ro && m.can_buy && x.stock > 0 ? <button className="btn small" onClick={() => a.send(g.id)}>Send material</button> : <Chip tone="bad">{units(g.short, x.unit)} short</Chip>)
                  : open && g.good > 0 && !g.coming ? <Chip tone="good">Has enough</Chip> : null}</li>
            ))}</ul>}
            {!ro && open && <div className="btns">
              {m.can_buy && <button className="btn small" onClick={() => a.buy(x)}>Record a purchase</button>}
              {!x.bought.length && <button className="btn small quiet" onClick={() => a.drop(x)}>Take off the list</button>}
            </div>}
          </article>
        );
      })}
      {m.spent > 0 && <p style={{ marginTop: 12 }}>Spent so far: <b>{inr(m.spent)}</b>. The terms were costed at {inr(m.planned)} for {plural(m.pieces, "piece")}.{m.spent > m.planned && <span className="bad"> That is {inr(m.spent - m.planned)} over.</span>}</p>}
      {!ro && open && <div className="btns"><button className="btn small" onClick={a.list}>Add a material</button></div>}
    </>
  );
}

export function BuyerReports({ v, a, ro }: { v: FederationView; a: MaterialActions; ro: boolean }) {
  if (!v.reports.length) return null;
  return (
    <section aria-labelledby="rep-h">
      <h2 id="rep-h" className="section-h">Problems the buyer reported</h2>
      <ul className="rows">{v.reports.map((r) => (
        <li key={r.id}><span><b>{plural(r.pieces, "piece")}</b>, {shortDate(r.at)}: {r.reason}<span className="soft" style={{ display: "block" }}>{r.label ? `Label ${r.label}${r.whose ? `: ${r.whose}` : ", not one of this order's"}. ` : "No label given. "}{r.answer ? `You answered: ${r.answer}` : ""}</span></span>
          {r.answer ? <Chip tone="good">Answered</Chip> : !ro && <button className="btn small" onClick={() => a.answer(r)}>Answer</button>}</li>
      ))}</ul>
    </section>
  );
}

/** Rejected pieces on the buyer's receipt, for pay to follow the maker. */
export const ReceiptLabels = ({ g }: { g: FedGroup }) => g.bundles.length ? <ByLabel bundles={g.bundles} name="Rejected pieces with a label (optional)" /> : null;
export const tagged = byLabel;

// ---- the leader ----

export function useLeaderChecks(v: LeaderView) {
  const ui = useUi(), base = url(v), group = `${base}/groups/${encodeURIComponent(v.group.id)}`;
  const toCheck = v.members.filter((m) => m.pieces && !m.handed_in && (m.pieces.first === null || m.pieces.first === "rework"));
  const look = (m?: LeaderMember) => {
    if (!m && !toCheck.length) return ui.toast("Every first piece has been checked.");
    const middle = !!m && m.pieces!.first === "passed", p = m?.pieces;
    ui.ask({
      title: middle ? `Look at a few of ${m!.name}'s pieces` : m ? `${m.name}'s first piece` : "Check a first piece",
      sub: <>{p?.note && <>You sent it back: {p.note.replace(/[.\s]+$/, "")}. </>}{middle ? "Three or four from different days are enough. Hold them against the sample: a mistake found now is not made again."
        : "Hold it against the sample: size, stitching, print. She makes the rest once it is right."}</>,
      fields: <>
        {!m && <Field label="Member"><select name="member">{toCheck.map((x) => <option key={x.id} value={x.id}>{x.name}{x.pieces!.first === "rework" ? ", sent back before" : ""}</option>)}</select></Field>}
        {middle ? <>
          <Field label="Pieces you looked at"><input name="pieces" type="number" min={1} max={m!.assignment!.accepted ?? undefined} required defaultValue={Math.min(4, m!.assignment!.accepted ?? 4)} /></Field>
          <Field label="How many had a fault"><input name="faulty" type="number" min={0} required defaultValue={0} /></Field>
        </> : <Field label="Is it right?"><select name="faulty" required defaultValue=""><option value="" disabled>Choose one</option><option value="0">Yes, it matches the sample</option><option value="1">No, she needs to fix something</option></select></Field>}
        <Field label="What to fix, if anything"><textarea name="note" rows={2} maxLength={500} /></Field>
      </>,
      submit: "Record check", done: "Recorded",
      onSubmit: (x) => post(`${base}/checks`, { member_id: m ? m.id : x.member, kind: middle ? "middle" : "first", pieces: +(x.pieces || 1), faulty: +x.faulty, note: x.note || null }),
    });
  };
  return {
    look, toCheck,
    fixed: () => ui.ask({
      title: "Has your group gone through every piece again?", sub: "First open each member whose pieces you mended and count them again. The federation then looks at some once more.",
      submit: "Yes, they are ready", done: "The federation checks them next", onSubmit: () => post(`${group}/dispatch-fixed`),
    }),
    receive: (item?: LeaderMaterialItem, move?: { id: number; amount: number }) => {
      const x = item ?? v.material!.items.find((i) => i.arriving.length)!, r = move ?? x.arriving[0];
      ui.ask({
        title: `Count the ${x.name.toLowerCase()}`, sub: `${units(r.amount, x.unit)} sent. Measure it, and hold it against the sample: same colour, same thickness, no tears or stains.`,
        fields: <>
          <Field label={`Good ${x.unit}s`}><input name="good" type="number" min={0} max={r.amount} required defaultValue={r.amount} /></Field>
          <Field label="What was missing or wrong, if anything"><textarea name="note" rows={2} maxLength={300} /></Field>
        </>,
        submit: "Record count", done: "Recorded; the federation sees it",
        onSubmit: (f) => post(`${base}/material-moves/${r.id}/received`, { good: +f.good, note: f.note || null }),
      });
    },
    handOut: (x: LeaderMaterialItem) => {
      const working = v.members.filter((m) => (m.assignment?.accepted ?? 0) > 0 || x.members[m.id]);
      ui.ask({
        title: `Hand out ${x.name.toLowerCase()}`, wide: true, sub: `Your group has ${units(x.left, x.unit)}. Write what each member has in all. If pieces move from one member to another, change both numbers.`,
        fields: <HandOut x={x} members={working} />, submit: "Save", done: "Saved",
        onSubmit: (f) => post(`${group}/material/${x.id}/hand-out`, { numbers: Object.fromEntries(working.map((m) => [m.id, +f[`h:${m.id}`]])) }),
      });
    },
    faulty: (x: LeaderMaterialItem) => ui.ask({
      title: `Faulty ${x.name.toLowerCase()}`, sub: "A fault you found only when cutting or stitching. The federation sees it and can send more.",
      fields: <>
        <Field label={`How many ${x.unit}s`}><input name="amount" type="number" min={1} max={x.left} required /></Field>
        <Field label="What is wrong"><textarea name="note" rows={2} maxLength={300} required /></Field>
      </>,
      submit: "Report it", done: "The federation sees it", onSubmit: (f) => post(`${group}/material/${x.id}/faulty`, { amount: +f.amount, note: f.note }),
    }),
    sendBack: (x: LeaderMaterialItem) => ui.ask({
      title: `Send back what is left of the ${x.name.toLowerCase()}`, sub: x.expect_left == null ? "Keep enough for the pieces still to be made." : `By the pieces handed in, about ${units(x.expect_left, x.unit)} should be left.`,
      fields: <Field label={`${x.unit[0].toUpperCase()}${x.unit.slice(1)}s going back`}><input name="amount" type="number" min={1} max={x.left} required defaultValue={x.expect_left || undefined} /></Field>,
      submit: "Record as sent back", done: "Recorded", onSubmit: (f) => post(`${group}/material/${x.id}/return`, { amount: +f.amount }),
    }),
    labels: () => ui.sheet("Labels for the bundles", "One on each member's bundle. The label doesn't show her name, but the federation can tell whose it is. Print them, or copy them by hand.", <Labels v={v} />),
  };
}

function HandOut({ x, members }: { x: LeaderMaterialItem; members: LeaderMember[] }) {
  const [vals, setVals] = useState<Record<string, number>>(() => Object.fromEntries(members.map((m) => [m.id, x.members[m.id] ?? x.suggest[m.id] ?? 0])));
  const sum = Object.values(vals).reduce((a, b) => a + (b || 0), 0);
  return (
    <div className="full">
      <div className="table-wrap"><table className="table">
        <thead><tr><th>Member</th><th className="r">Pieces</th><th className="r">Suggested</th><th className="r">Has in all</th></tr></thead>
        <tbody>{members.map((m) => (
          <tr key={m.id}><td>{m.name}</td><td className="r">{n(m.assignment?.accepted)}</td><td className="r">{n(x.suggest[m.id])}</td>
            <td className="r"><input className="num-in" name={`h:${m.id}`} type="number" min={0} required aria-label={`${x.name} for ${m.name}`} value={vals[m.id]} onChange={(e) => setVals({ ...vals, [m.id]: +e.target.value })} /></td></tr>
        ))}</tbody>
      </table></div>
      <p className={sum > x.left ? "bad" : ""} aria-live="polite">{n(sum)} of {units(x.left, x.unit)}.{sum > x.left && " That is more than your group has."}</p>
    </div>
  );
}

function Labels({ v }: { v: LeaderView }) {
  const all = v.members.filter((m) => m.pieces).map((m) => <div key={m.id}><b>{m.pieces!.label}</b><span>{v.order.product}</span></div>);
  return <>
    <div className="labels">{all}</div>
    {createPortal(<div className="labels print-sheet" aria-hidden="true">{all}</div>, document.body)}
    <div className="btns"><button className="btn ink" type="button" onClick={() => window.print()}>Print</button></div>
  </>;
}

type Checks = ReturnType<typeof useLeaderChecks>;

/** The group's material: what is coming, what it has, what is with members. */
export function LeaderMaterial({ v, a }: { v: LeaderView; a: Checks }) {
  const app = useApp(), m = v.material, mine = app.me.user.role === "leader";
  if (!m || !m.items.some((x) => x.good || x.arriving.length || x.faulty)) return null;
  const working = v.members.some((x) => (x.assignment?.accepted ?? 0) > 0), over = !!v.delivery || v.order.cancelled || ["inspect", "fixing", "receipt"].includes(v.stage.stage);
  return (
    <section aria-labelledby="lmat-h">
      <h2 id="lmat-h" className="section-h">Material</h2>
      {m.items.map((x) => (
        <article key={x.id} className="material">
          <h3>{x.name}</h3>
          {x.arriving.map((r) => <div className="job" key={r.id}><span className="what"><b>{units(r.amount, x.unit)} on the way</b><span>Sent on {shortDate(r.at)}. Count and check it when it arrives.</span></span>
            {mine && <button className="btn small" onClick={() => a.receive(x, r)}>It has arrived</button>}</div>)}
          <p>{x.good ? <>Your group has <b>{units(x.left, x.unit)}</b>{x.need && !over ? `; its pieces need ${n(x.need)}, with the extra for waste` : ""}. {x.handed ? `${n(x.handed)} handed out to members.` : ""}</> : "None in the group yet."}{x.faulty > 0 && ` ${n(x.faulty)} faulty.`}{x.returned > 0 && ` ${n(x.returned)} sent back.`}</p>
          {mine && x.left > 0 && <div className="btns">
            {working && !over && <button className="btn small" onClick={() => a.handOut(x)}>{x.handed ? "Change what members have" : "Hand it out"}</button>}
            {!over && <button className="btn small" onClick={() => a.faulty(x)}>Report a fault</button>}
            {over && <button className="btn small" onClick={() => a.sendBack(x)}>Send back what is left</button>}
          </div>}
        </article>
      ))}
    </section>
  );
}

export const firstNames = (v: LeaderView) => names(v.members.filter((m) => m.pieces && !m.handed_in && m.pieces.first !== "passed").map((m) => m.name));
