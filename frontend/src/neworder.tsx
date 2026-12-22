// A new order: Paaludar reads the buyer's purchase order (pasted text, a voice note or a photo) into
// a draft, shows where it read each value, and the office bearer checks every field before saving.

import { useRef, useState, type FormEvent } from "react";
import { api, ApiError, post, send } from "./api";
import { useApp } from "./appContext";
import { readExtras } from "./extras";
import { capital, inr, n } from "./format";
import { Field, useUi } from "./ui";

type Way = "text" | "voice" | "photo";
const WAYS: Record<Way, string> = { text: "Paste the text", voice: "Voice note", photo: "Photo of the order" };

interface Intake {
  draft: Record<string, unknown> & { spec?: Record<string, string>; trade?: string };
  fields: Record<string, { value: unknown; quote?: string; problem?: string }>;
  source: { kind: Way; text: string };
  ready: boolean;
  to_check: string[];
  notes?: string;
  spec?: { name: string; value: string; found_in_source: boolean }[];
}
interface Source { kind: Way; text: string; photo: string | null; why?: string }

export function NewOrder() {
  const app = useApp();
  const [step, setStep] = useState<{ fed: string; res: Intake | null; src: Source } | null>(null);
  if (step) return <Draft {...step} />;
  return <Read onRead={(fed, res, src) => setStep({ fed, res, src })} feds={app.feds} />;
}

function Read({ onRead, feds }: { onRead: (fed: string, res: Intake | null, src: Source) => void; feds: { id: string; name: string }[] }) {
  const app = useApp(), ui = useUi();
  const [way, setWay] = useState<Way>("text");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<string | null>(null);
  const paste = useRef<HTMLTextAreaElement>(null), { sampleOrder } = readExtras();
  const fedOf = (fd: FormData) => String(fd.get("federation_id") ?? feds[0]?.id ?? "");

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget), fed = fedOf(fd);
    fd.set("federation_id", fed);
    fd.append("today", app.day);
    const src: Source = { kind: way, text: way === "text" ? String(fd.get("text")) : "", photo: way === "photo" ? preview : null };
    setBusy(true);
    try {
      const res = way === "text"
        ? await post<Intake>("/intake/text", { federation_id: fed, text: fd.get("text"), today: app.day })
        : await send<Intake>(`/intake/${way}`, fd);
      onRead(fed, res, src);
    } catch (err) {
      if ((err as ApiError).status === 503) onRead(fed, null, { ...src, why: `It couldn't be read automatically (${(err as Error).message}).` });
      else { ui.toast((err as Error).message, true); setBusy(false); }
    }
  };

  return (
    <div className="page-col">
      <div className="page-head">
        <h1>New order</h1>
        <p className="soft">Give Paaludar the buyer's purchase order. It fills in a draft and shows where it read each value; you check every field before the order is saved.</p>
      </div>
      <div className="ways" role="group" aria-label="How the order came">
        {(Object.keys(WAYS) as Way[]).map((k) => <button key={k} type="button" className="btn small" aria-pressed={k === way} onClick={() => { setWay(k); setPreview(null); }}>{WAYS[k]}</button>)}
      </div>
      <form className="dlg-form" onSubmit={submit} key={way}>
        {feds.length > 1 && <Field label="Federation"><select name="federation_id">{feds.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></Field>}
        {way === "text" && <Field label="The purchase order, as the buyer sent it"><textarea ref={paste} name="text" rows={12} maxLength={20000} required /></Field>}
        {way === "text" && sampleOrder && <div><button className="btn small" type="button" onClick={() => { paste.current!.value = sampleOrder(app.day); }}>Use the sample order</button></div>}
        {way === "voice" && <>
          <Field label="Language"><select name="language"><option value="kn">Kannada</option><option value="hi">Hindi</option><option value="en">English</option></select></Field>
          <Field label="Voice note, 30 seconds at most"><input name="audio" type="file" accept="audio/*,.ogg,.opus,.amr" required /></Field>
        </>}
        {way === "photo" && <>
          <Field label="Photo of the order page: flat, in good light, the whole page">
            <input name="photo" type="file" accept="image/jpeg,image/png,image/webp" required
              onChange={(e) => { const f = e.currentTarget.files?.[0]; setPreview(f ? URL.createObjectURL(f) : null); }} />
          </Field>
          {preview && <img className="preview" src={preview} alt="The photo you chose" />}
        </>}
        <div className="btns">
          <button className="btn ink" disabled={busy}>{busy ? (way === "voice" ? "Listening and reading" : "Reading the order") : "Read the order"}</button>
          <button className="btn" type="button" onClick={() => onRead(feds[0]?.id ?? "", null, { kind: way, text: "", photo: null })}>Fill in by hand</button>
          <button className="btn quiet" type="button" onClick={() => app.go("home")}>Cancel</button>
        </div>
      </form>
    </div>
  );
}

const FIELDS: [string, string, string, "text" | "int" | "rs" | "date"][] = [ // intake field, label, order field, kind
  ["buyer", "Buyer", "buyer", "text"], ["product", "Product", "product", "text"], ["quantity", "Pieces", "quantity", "int"],
  ["price_per_piece_rupees", "Price a piece (₹)", "price_per_piece", "rs"],
  ["material_per_piece_rupees", "Material a piece (₹)", "material_per_piece", "rs"],
  ["overhead_total_rupees", "Other costs for the whole order (₹)", "overhead_total", "rs"], ["due", "Due date", "due", "date"],
];
const paise = (x: unknown) => Math.round(parseFloat(String(x || "0").replace(/,/g, "")) * 100);

function Draft({ fed, res, src }: { fed: string; res: Intake | null; src: Source }) {
  const app = useApp(), ui = useUi();
  const dr = res?.draft ?? {}, fs = res?.fields ?? {};
  const text = res?.source.text ?? src.text ?? "";
  const from = ({ text: "The order as pasted", voice: "What was heard in the voice note", photo: "Copied from the photo" } as const)[res?.source.kind ?? src.kind];
  const [spec, setSpec] = useState<[string, string][]>(() => Object.entries(dr.spec ?? {}));
  const [trade, setTrade] = useState(String(dr.trade ?? ""));
  const [guessed, setGuessed] = useState(!!dr.trade); // a trade the office bearer picked herself is never replaced
  const [count, setCount] = useState(Number(dr.quantity) || 0);
  const [price, setPrice] = useState(dr.price_per_piece != null ? String(Number(dr.price_per_piece) / 100) : "");
  const [busy, setBusy] = useState(false);
  const sub = !res ? `${src.why ? src.why + " " : ""}Fill in the order by hand.`
    : res.ready ? "Every value was found in the order. Check each one against it before saving."
    : `${res.to_check.length === 1 ? "One field is" : `${res.to_check.length} fields are`} left empty for you: the reason is under each. Check the rest against the order too.`;
  const dropped = (res?.spec ?? []).filter((x) => !x.found_in_source);
  const reserve = Math.floor(count / 10);

  const guess = async (product: string) => {
    if (trade && !guessed) return;
    const g = await api<{ trade: string | null }>(`/trades/guess?product=${encodeURIComponent(product)}`).catch(() => null);
    if (g?.trade) { setTrade(g.trade); setGuessed(true); }
  };

  const save = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true);
    try {
      const o = await post<{ id: number }>("/orders", {
        federation_id: fed, buyer: d.buyer.trim(), product: d.product.trim(), trade: d.trade,
        spec: Object.fromEntries(spec.map(([k, x]) => [k.trim(), x.trim()]).filter(([k, x]) => k && x)),
        quantity: +d.quantity, price_per_piece: paise(d.price_per_piece), material_per_piece: paise(d.material_per_piece),
        overhead_total: paise(d.overhead_total), due: d.due,
      });
      ui.toast(`Saved order #${o.id}`);
      await app.refresh();
      app.showOrder(o.id);
      app.go("home");
    } catch (err) { ui.toast((err as Error).message, true); setBusy(false); }
  };

  return (
    <div className="page-col wide">
      <div className="page-head"><h1>Check the order</h1><p className="soft">{sub}</p></div>
      <div className="draft">
        <div className="source">
          {src.photo && <img className="preview" src={src.photo} alt="The photo of the order" />}
          {text && <><h2 className="section-h">{from}</h2><pre>{text}</pre></>}
          {res?.notes && <p className="soft">{res.notes}</p>}
          <aside className="order-summary" aria-live="polite">
            <p className="soft">Order value</p>
            <p className="big"><b>{count && price ? inr(count * paise(price)) : "Not known yet"}</b></p>
            <p>First given to groups: <b>{count ? n(count - reserve) : "not known yet"}</b>. Kept in reserve, a tenth: <b>{count ? n(reserve) : "not known yet"}</b>.</p>
          </aside>
        </div>
        <form className="dlg-form" onSubmit={save}>
          {FIELDS.map(([k, label, key, kind]) => {
            const f = fs[k], v = dr[key], opt = key === "overhead_total";
            const val = v == null || (opt && !v && f?.problem) ? "" : kind === "rs" ? String(Number(v) / 100) : String(v);
            const bad = !!f?.problem && !(opt && f.problem === "not in the purchase order");
            const why = !f ? (opt ? "Leave empty if there are none." : "")
              : bad ? (f.value != null && f.value !== "" ? `Read as ${String(f.value)}, but ${f.problem}.` : `${capital(f.problem!)}.`)
              : f.problem ? "Not in the order. Leave empty if there are none." : f.quote ? `From "${f.quote}"` : "";
            const common = { id: `f-${key}`, name: key, "aria-describedby": `w-${key}`, required: !opt };
            return (
              <div key={key} style={{ display: "contents" }}>
                <div className={`field${bad ? " flag" : ""}`}>
                  <label htmlFor={`f-${key}`}>{label}</label>
                  {kind === "int" ? <input type="number" min={1} step={1} {...common} defaultValue={val} onChange={(e) => setCount(e.currentTarget.valueAsNumber || 0)} />
                    : kind === "rs" ? <input inputMode="decimal" pattern="[0-9,]+(\.[0-9]{1,2})?" {...common} defaultValue={val} onChange={key === "price_per_piece" ? (e) => setPrice(e.currentTarget.value) : undefined} />
                    : kind === "date" ? <input type="date" min={app.day} {...common} defaultValue={val} />
                    : <input {...common} defaultValue={val} onBlur={key === "product" ? (e) => guess(e.currentTarget.value) : undefined} />}
                  <span className={`note${bad ? " bad" : ""}`} id={`w-${key}`}>{why}</span>
                </div>
                {key === "product" && (
                  <div className="field">
                    <label htmlFor="f-trade">Who can make it</label>
                    <select id="f-trade" name="trade" required aria-describedby="w-trade" value={trade} onChange={(e) => { setTrade(e.target.value); setGuessed(false); }}>
                      <option value="">Choose a trade</option>
                      {app.trades.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
                    </select>
                    <span className="note" id="w-trade">{guessed ? "Guessed from the product's words. " : ""}Only groups with members in this trade get a share.</span>
                  </div>
                )}
              </div>
            );
          })}
          <fieldset className="spec full">
            <legend>Specification</legend>
            {spec.map(([k, x], i) => (
              <div className="spec-row" key={i}>
                <input aria-label="What" placeholder="size" value={k} onChange={(e) => setSpec(spec.map((r, j) => (j === i ? [e.target.value, r[1]] : r)))} />
                <input aria-label="Value" placeholder="14 x 16 inch" value={x} onChange={(e) => setSpec(spec.map((r, j) => (j === i ? [r[0], e.target.value] : r)))} />
                <button className="btn quiet" type="button" onClick={() => setSpec(spec.filter((_, j) => j !== i))}>Remove</button>
              </div>
            ))}
            <div><button className="btn small" type="button" onClick={() => setSpec([...spec, ["", ""]])}>Add a line</button></div>
            {dropped.length > 0 && <p className="bad">Left out, because the words aren't in the order: {dropped.map((x) => `${x.name} ${x.value}`).join("; ")}.</p>}
          </fieldset>
          <div className="btns full">
            <button className="btn ink" disabled={busy}>Save order</button>
            <button className="btn quiet" type="button" onClick={() => app.go("home")}>Cancel</button>
          </div>
        </form>
      </div>
    </div>
  );
}
