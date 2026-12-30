// Face to face: a member keys her own PIN on this phone, reads (or hears) her pay in her own language and
// votes, or confirms a new account. Her PIN stays in this panel only until she has answered.

import { useEffect, useState, type FormEvent } from "react";
import { post } from "./api";
import { rs } from "./format";
import type { Statement } from "./types";
import { Facts, Field, useUi, type Ui } from "./ui";

type Reply = { ok: boolean; locked?: boolean; say?: string; language?: string; text?: string; to?: string; statement?: Statement; words?: Record<string, string> };

/** A voice on this phone for her language, if it has one. */
function useVoice(lang?: string) {
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    const synth = window.speechSynthesis as SpeechSynthesis | undefined;
    if (!synth) return;
    const load = () => setVoices(synth.getVoices());
    load();
    synth.addEventListener("voiceschanged", load);
    return () => { synth.removeEventListener("voiceschanged", load); synth.cancel(); };
  }, []);
  return lang ? voices.find((x) => x.lang.toLowerCase().startsWith(lang)) : undefined;
}

function Face({ name, url, field, yes, no, ask }: { name: string; url: string; field: string; yes: [string, unknown]; no: [string, unknown]; ask: string }) {
  const ui = useUi();
  const [pin, setPin] = useState(""), [busy, setBusy] = useState(false), [wrong, setWrong] = useState("");
  const [seen, setSeen] = useState<Reply | null>(null), [end, setEnd] = useState<string | null>(null);
  const voice = useVoice(seen?.language);
  const send = async (more: Record<string, unknown> = {}) => {
    setBusy(true);
    try {
      const r = await post<Reply>(url, { pin, ...more });
      if (!r.ok) { setPin(""); setSeen(null); setWrong(r.say ?? ""); if (r.locked) { ui.close(); ui.toast(`${name}'s PIN is locked after wrong tries. Set a new one with her.`, true); ui.reload(); } }
      else if (field in more) { setPin(""); setEnd(r.say ?? ""); ui.reload(); }
      else { setWrong(""); setSeen(r); }
    } catch (e) { ui.toast((e as Error).message, true); }
    finally { setBusy(false); }
  };
  if (end !== null) return <p className="hers" translate="no" role="status">{end}</p>;
  if (!seen) return (
    <form className="dlg-form" onSubmit={(e: FormEvent) => { e.preventDefault(); void send(); }}>
      {wrong && <p className="bad" translate="no" role="alert">{wrong}</p>}
      <Field label={`${name}'s PIN (4 digits)`}>
        <input name="pin" type="password" inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required autoComplete="off" value={pin}
          onChange={(e) => setPin(e.target.value.replace(/[^0-9]/g, "").slice(0, 4))} />
      </Field>
      <div className="dlg-row"><button className="btn ink" disabled={busy || pin.length !== 4}>Show her</button></div>
    </form>
  );
  const w = seen.words!, st = seen.statement;
  return (
    <div className="dlg-form">
      <p className="hers" translate="no" lang={seen.language}>{seen.text}</p>
      {st && <Facts rows={[["Handed in", st.made], ["Paid for", st.paid_pieces], ["Her share", rs(st.share_inr)]]} />}
      {seen.to && <Facts rows={[["New account", seen.to]]} />}
      {voice && <div><button className="btn small" type="button" onClick={() => {
        const u = new SpeechSynthesisUtterance(`${seen.text} ${w[ask]}`); u.voice = voice; u.lang = voice.lang; u.rate = 0.9;
        window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
      }}>Read it aloud</button></div>}
      <p className="hers" translate="no" lang={seen.language}><b>{w[ask]}</b></p>
      <div className="hers-answer" translate="no" lang={seen.language}>
        <button className="btn ink" type="button" disabled={busy} onClick={() => send({ [field]: yes[1] })}>{w[yes[0]]}</button>
        <button className="btn" type="button" disabled={busy} onClick={() => send({ [field]: no[1] })}>{w[no[0]]}</button>
      </div>
    </div>
  );
}

export const herPay = (ui: Ui, name: string, line: number) => ui.sheet(`${name}'s pay`,
  "Hand her the phone. She keys her own PIN, sees her pay and gives her own answer. The record says it was given on your phone.",
  <Face name={name} url={`/payout-lines/${line}/in-person`} field="vote" ask="vote_ask" yes={["vote_yes", "approve"]} no={["vote_no", "dispute"]} />);

export const herAccount = (ui: Ui, name: string, id: string) => ui.sheet(`${name}'s new account`,
  "Hand her the phone. Nothing is paid to the new account until she says it is hers.",
  <Face name={name} url={`/members/${encodeURIComponent(id)}/payout-account/in-person`} field="accept" ask="account_ask" yes={["account_yes", true]} no={["account_no", false]} />);
