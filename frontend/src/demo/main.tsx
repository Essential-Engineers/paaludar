// Demo mode only: a bar to switch between the simulated accounts and pick the day, one-click
// accounts under the sign-in form, and a member's call played on screen (or rung for real on the
// test phone). Built as its own file (assets/demo-*.js); the server adds it to the page and serves
// it only with PAALUDAR_DEMO. Styles are inline so the main stylesheet carries none of it.

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api, post } from "../api";
import { active, add, lang } from "../../../src/paaludar/web/i18n/i18n.js";
import { EXTRAS_EVENT, type BarProps, type CallButtonsProps } from "../extras";
import type { Call, LeaderMember, Me } from "../types";

interface DemoUser { id: number; name: string; role: string }

const ROLE: Record<string, string> = { admin: "Platform admin", office_bearer: "Office bearer", leader: "Group leader", viewer: "Viewer, read only" };
const LANG: Record<string, string> = { kn: "Kannada", hi: "Hindi", en: "English" };
const FLOW: Record<string, string> = { offer: "Extra work", accept: "Her number for this order", checkin: "Tonight's count",
  statement: "Her statement and vote", account: "Confirm her new account" };
const PLAY: Record<string, string> = { offer: "Play her offer", accept: "Play her call", checkin: "Play tonight's call", statement: "Play her vote call", account: "Play her account call" };
const CALL_STATUS: Record<string, string> = { dialled: "Ringing her phone", ringing: "Ringing her phone", "in-progress": "On the call", completed: "Call ended",
  busy: "Her phone was busy", "no-answer": "She didn't pick up", failed: "The call didn't go through", canceled: "Call ended" };

const bar: CSSProperties = { background: "#061f20", color: "#ffffff", fontSize: 14, display: "flex", flexWrap: "wrap", alignItems: "center", gap: "6px 16px", padding: "6px 16px" };
const control: CSSProperties = { font: "inherit", minHeight: 40, padding: "4px 10px", borderRadius: 6, border: "1px solid #7fa09e", backgroundColor: "#061f20", color: "#ffffff", colorScheme: "dark" };
const ARROW = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 20' fill='none' stroke='%23ffffff' stroke-width='2.6' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M5 8l5 5 5-5'/%3E%3C/svg%3E\")"; // the stylesheet's, in white
const said: CSSProperties = { listStyle: "none", margin: 0, padding: 12, maxHeight: 280, overflowY: "auto", display: "flex", flexDirection: "column", gap: 8, background: "#e9f0ee", borderRadius: 10 };
const line = (her: boolean): CSSProperties => ({ alignSelf: her ? "flex-end" : "flex-start", maxWidth: "85%", padding: "8px 12px", borderRadius: 12,
  background: her ? "#0b6562" : "#ffffff", color: her ? "#ffffff" : "#0f2a2b" });
const keys: CSSProperties = { display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 8 };

function useDemoUsers() {
  const [users, setUsers] = useState<DemoUser[]>([]);
  useEffect(() => {
    const get = () => api<DemoUser[]>("/auth/demo-users").then(setUsers, () => setUsers([]));
    get();
    window.addEventListener("paaludar:accounts", get);
    return () => window.removeEventListener("paaludar:accounts", get);
  }, []);
  return users;
}

function DemoBar({ me, day, setDay, signedIn }: BarProps) {
  const users = useDemoUsers();
  const phone = window.innerWidth < 600; // two rows instead of four
  const [error, setError] = useState("");
  const pick = async (id: number) => {
    try { setError(""); history.replaceState(null, "", location.pathname); signedIn(await post<Me>("/auth/demo-login", { user_id: id })); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <div style={bar} role="region" aria-label="Demo controls">
      {!phone && <strong>Demo</strong>}
      <label style={{ display: "flex", alignItems: "center", gap: 8, flex: phone ? "1 1 0" : "0 1 auto", minWidth: 0 }}>{!phone && <span style={{ whiteSpace: "nowrap" }}>Signed in as</span>}
        <select aria-label="Signed in as" style={{ ...control, backgroundImage: ARROW, minWidth: 0, width: phone ? "100%" : undefined, flex: "1 1 auto" }} value={me?.user.id ?? ""} onChange={(e) => pick(Number(e.target.value))}>
          {!me && <option value="">Choose an account</option>}
          {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
      </label>
      <label style={{ display: "flex", alignItems: "center", gap: 8 }}>{!phone && "Day"}
        <input aria-label="Day" style={control} type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
      </label>
      <span style={{ marginLeft: phone ? 0 : "auto", opacity: 0.85 }}>Simulated data. Never use the call player for real members.</span>
      {error && <span role="alert">{error}</span>}
    </div>
  );
}

function DemoAccounts({ signedIn }: { signedIn: (me: Me) => void }) {
  const users = useDemoUsers();
  const [error, setError] = useState("");
  if (!users.length) return null;
  return (
    <section aria-labelledby="demo-accts">
      <h2 id="demo-accts" style={{ fontSize: 19, fontWeight: 700 }}>Demo accounts</h2>
      <p className="soft">Simulated data. One click signs in.</p>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 12 }}>
        {users.map((u) => (
          <button key={u.id} className="btn" style={{ justifyContent: "space-between" }} type="button"
            onClick={() => post<Me>("/auth/demo-login", { user_id: u.id }).then(signedIn, (e: Error) => setError(e.message))}>
            <span>{u.name}</span><span className="soft" style={{ fontWeight: 400 }}>{ROLE[u.role]}</span>
          </button>
        ))}
      </div>
      {error && <p className="err" role="alert">{error}</p>}
    </section>
  );
}

function CallButtons({ member, orderId, day, ringReal, reload }: CallButtonsProps) {
  const [playing, setPlaying] = useState<Call | null>(null);
  const [screen, setScreen] = useState(false);
  if (!member.calls.length) return null;
  const done = () => { setPlaying(null); setScreen(false); reload(); };
  return <>
    {member.calls.map((c) => (
      <button key={c.flow} className="btn ink" type="button" onClick={() => { setScreen(!ringReal); setPlaying(c); }}>
        {ringReal ? "Ring her phone" : PLAY[c.flow]}<span style={{ fontWeight: 400, marginLeft: 8, opacity: 0.85 }}>{c.giver ? `${c.giver}'s pieces` : FLOW[c.flow]}</span>
      </button>
    ))}
    {playing && (screen
      ? <PhoneScreen m={member} call={playing} orderId={orderId} day={day} close={done} />
      : <RingReal m={member} call={playing} orderId={orderId} day={day} close={done} onScreen={() => setScreen(true)} />)}
  </>;
}

function DemoDialog({ title, sub, close, children }: { title: string; sub: string; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    if (!d.open) d.showModal();
    d.addEventListener("close", close);
    return () => d.removeEventListener("close", close);
  }, [close]);
  return (
    <dialog ref={ref} className="dlg" aria-labelledby="call-h">
      <h2 id="call-h">{title}</h2>
      <p className="dlg-sub">{sub}</p>
      {children}
    </dialog>
  );
}

function PhoneScreen({ m, call, orderId, day, close }: { m: LeaderMember; call: Call; orderId: number; day: string; close: () => void }) {
  const [id, setId] = useState<number | null>(null);
  const [lines, setLines] = useState<{ text: string; her: boolean }[]>([]);
  const [ended, setEnded] = useState(false);
  const [lang, setLang] = useState(m.language);
  const [typed, setTyped] = useState("");
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => { list.current?.scrollTo(0, 1e6); }, [lines]);

  const turn = async (body: { digits?: string; speech?: string } | null, shown?: string) => {
    if (shown != null) setLines((x) => [...x, { text: shown, her: true }]);
    try {
      const r = id == null
        ? await post<{ call: number; say: string; done: boolean }>("/calls", { flow: call.flow, member_id: m.id, order_id: orderId, ref_id: call.ref, day, language: lang })
        : await post<{ call: number; say: string; done: boolean }>(`/calls/${id}/input`, body);
      setId(r.call); setLines((x) => [...x, { text: r.say, her: false }]); setEnded(r.done);
    } catch (e) { setLines((x) => [...x, { text: (e as Error).message, her: true }]); setEnded(true); }
  };
  const sendTyped = () => { const x = typed.trim(); if (!x) return; setTyped(""); turn(/^[0-9*#]+$/.test(x) ? { digits: x } : { speech: x }, x); };

  return (
    <DemoDialog title={`${m.name}: ${FLOW[call.flow]}`} sub="What her phone says, played here through the same call. Press keys or type what she says." close={close}>
      <div className="dlg-form">
        <label className="field">Language
          <select value={lang} disabled={id != null} onChange={(e) => setLang(e.target.value)}>
            <option value={m.language}>{LANG[m.language]} (hers)</option>{m.language !== "en" && <option value="en">English</option>}
          </select>
        </label>
        {id == null && !ended && <p className="soft">Choose the language, then ring.</p>}
        <ol ref={list} style={said} aria-live="polite">{lines.map((x, i) => <li key={i} style={line(x.her)}>{x.text}</li>)}</ol>
        {id == null && !ended && <div><button className="btn ink" type="button" onClick={() => turn(null)} autoFocus>Ring her phone (on screen)</button></div>}
        {id != null && !ended && <>
          <div style={keys}>{["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"].map((k) =>
            <button key={k} className="btn" type="button" onClick={() => turn({ digits: k }, k)}>{k}</button>)}</div>
          <div style={{ display: "flex", gap: 8 }}>
            <input aria-label="What she says or presses" placeholder="Digits or words she says" value={typed} style={{ flex: 1, minHeight: 48, padding: "8px 14px", border: "1px solid #7a9190", borderRadius: 8 }}
              onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); sendTyped(); } }} />
            <button className="btn" type="button" onClick={sendTyped}>Send</button>
          </div>
        </>}
        <div className="dlg-row"><button className={`btn${ended ? " ink" : ""}`} type="button" onClick={close}>{ended ? "Close" : "Hang up"}</button></div>
      </div>
    </DemoDialog>
  );
}

function RingReal({ m, call, orderId, day, close, onScreen }: { m: LeaderMember; call: Call; orderId: number; day: string; close: () => void; onScreen: () => void }) {
  const [state, setState] = useState("Placing the call");
  const [lines, setLines] = useState<{ text: string; her: boolean }[]>([]);
  const [over, setOver] = useState(false);
  useEffect(() => {
    let stopped = false, timer = 0, last: string | null = null;
    const follow = async (id: number) => {
      if (stopped) return;
      try {
        const r = await api<{ status: string; say: string | null; done: boolean }>(`/calls/${id}/progress`);
        if (r.say && r.say !== last && r.status !== "dialled") { last = r.say; setLines((x) => [...x, { text: r.say!, her: false }]); }
        const ended = r.done || ["completed", "busy", "no-answer", "failed", "canceled"].includes(r.status);
        setState(r.done ? "Done: saved from her answers" : CALL_STATUS[r.status] || "On the call");
        if (ended) { setOver(true); return; }
      } catch { /* keep following; a slow poll is not a failed call */ }
      timer = window.setTimeout(() => follow(id), 1200);
    };
    post<{ call: number }>("/calls/dial", { flow: call.flow, member_id: m.id, order_id: orderId, ref_id: call.ref, day })
      .then((r) => { setState("Ringing her phone"); follow(r.call); }, (e: Error) => { setState("The call couldn't be placed"); setLines([{ text: e.message, her: true }]); setOver(true); });
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [m.id, call.flow, call.ref, orderId, day]);
  return (
    <DemoDialog title={`${m.name}: ${FLOW[call.flow]}`} sub={`A real call to the test phone, in ${LANG[m.language]}. What Paaludar says appears here as the call goes on.`} close={close}>
      <div className="dlg-form">
        <p><b>{state}</b></p>
        <ol style={said} aria-live="polite">{lines.map((x, i) => <li key={i} style={line(x.her)}>{x.text}</li>)}</ol>
        <div className="dlg-row">
          {!over && <button className="btn quiet" type="button" onClick={onScreen}>Run it on screen instead</button>}
          <button className="btn" type="button" onClick={close}>Close</button>
        </div>
      </div>
    </DemoDialog>
  );
}

// Read without an AI service by src/paaludar/demo_reader.py, which looks for these labels.
const sampleOrder = (day: string) => {
  const due = new Date(new Date(`${day}T00:00:00Z`).getTime() + 28 * 86400000)
    .toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  return `PURCHASE ORDER (simulated)

Buyer: Simulated Cooperative Stores
Product: cloth bag
Quantity: 2,000 pcs
Price per piece: Rs 52
Material per piece: Rs 18.50
Other costs: Rs 6,000
Delivery by: ${due}
Size: 14 x 16 inch
Fabric: unbleached cotton
Print: one colour logo on the front`;
};

window.paaludarExtras = { ...window.paaludarExtras, Bar: DemoBar, SignInExtra: DemoAccounts, CallButtons, sampleOrder };
const ready = () => window.dispatchEvent(new Event(EXTRAS_EVENT));
if (active) fetch(`/i18n/demo.${lang === "en" ? "hi" : lang}.json`).then((r) => r.json()).then(add).catch(() => undefined).then(ready);
else ready();
