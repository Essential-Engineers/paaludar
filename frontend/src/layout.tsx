import { useState, type ReactNode } from "react";
import { useApp } from "./appContext";
import { capital, dayTitle, n, plural, roundName, shortDate, todayIndia } from "./format";
import type { TodayItem } from "./types";

/** The page's heading: the day, what it is about, one line of terms, and the order picker beside it. */
export function OrderHead({ day, title, line, picker }: { day: string; title: string; line: string; picker: ReactNode }) {
  return (
    <div className="head">
      <div className="head-text">
        <p className="kicker">{dayTitle(day)}</p>
        <h1>{title}</h1>
        <p className="soft">{line}</p>
      </div>
      {picker}
    </div>
  );
}

const STEP: Record<string, string> = { cost: "Cost", split: "Split", ready: "Sample and material", members: "Members agree", making: "Making", delivery: "Delivery", vote: "Vote", paid: "Paid" };

/** The order's life as a line of steps. Groups move on their own, so several steps can be current:
 *  `at` is the step each group is on (one entry while the whole order is being planned). */
export function Steps({ steps, at, count }: { steps: string[]; at: string[]; count?: boolean }) {
  const first = Math.min(...at.map((x) => steps.indexOf(x)));
  const finished = at.every((x) => x === steps[steps.length - 1]);
  return (
    <ol className="steps" aria-label="Where the order is">
      {steps.map((step, i) => {
        const here = at.filter((x) => x === step).length;
        const state = finished || i < first ? "done" : here ? "here" : "next";
        return (
          <li key={step} className={state} aria-current={state === "here" ? "step" : undefined}>
            <span>{STEP[step] ?? step}</span>
            {count && here > 0 && <small>{plural(here, "group")}</small>}
          </li>
        );
      })}
    </ol>
  );
}

/** A bar with an optional mark: where the work should be by now, or the votes needed.
 *  With no label it is decoration: the text beside it says the same. */
export function Meter({ part, whole, mark, label }: { part: number; whole: number; mark?: number; label: string }) {
  const pct = (x: number) => `${whole ? Math.min(100, Math.max(0, (x / whole) * 100)) : 0}%`;
  return (
    <span className="meter" {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}>
      <i style={{ width: pct(part) }} />
      {mark !== undefined && mark > 0 && <b style={{ left: pct(mark) }} />}
    </span>
  );
}

/** Which order (and, for a leader of more than one group, which group) the page shows. It sits in
 *  the page beside the heading, not in the top bar. */
export function Picker({ orderId, groupId, setGroup }: { orderId: number; groupId?: string; setGroup?: (id: string) => void }) {
  const app = useApp();
  const groups = app.me.groups.filter((g) => app.orders.find((o) => o.id === orderId)?.groups.includes(g.id));
  return (
    <div className="picker">
      <label>
        Order
        <select value={orderId} onChange={(e) => app.showOrder(Number(e.target.value))}>
          {app.orders.map((o) => <option key={o.id} value={o.id}>#{o.id} {capital(o.product)}, {o.buyer}{o.round > 1 ? ` (${roundName(o.round)})` : ""}{o.status === "cancelled" ? " (cancelled)" : ""}</option>)}
        </select>
      </label>
      {setGroup && groups.length > 1 && (
        <label>
          Group
          <select value={groupId} onChange={(e) => setGroup(e.target.value)}>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}

const LATEST = 5;

/** What happened on the order that day, from the event log, newest first: the last few, then all on request. */
export function Today({ items, day }: { items: TodayItem[] | null; day: string }) {
  const [all, setAll] = useState(false);
  if (items === null) return null; // not loaded, or it failed: the rest of the page still works
  const title = day === todayIndia() ? "What happened today" : `What happened on ${shortDate(day)}`;
  const newest = [...items].reverse();
  return (
    <section aria-labelledby="today-h">
      <h2 id="today-h" className="section-h">{title}</h2>
      {items.length === 0 ? <p className="soft">Nothing recorded yet.</p> : (
        <ol className="today">
          {(all ? newest : newest.slice(0, LATEST)).map((x) => <li key={items.indexOf(x)}><time>{x.at}</time><span>{x.text}</span></li>)}
        </ol>
      )}
      {items.length > LATEST && (
        <button className="btn small" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show the latest only" : `Show all ${n(items.length)}`}</button>
      )}
    </section>
  );
}
