import { useApp } from "./appContext";
import { capital, dayTitle, shortDate, todayIndia } from "./format";
import type { TodayItem } from "./types";

export function DayHead({ day, line }: { day: string; line: string }) {
  return (
    <div className="day">
      <h1>{dayTitle(day)}</h1>
      <p>{line}</p>
    </div>
  );
}

/** Which order (and, for a leader of more than one group, which group) the page shows. It sits in
 *  the page above the day, not in the top bar. */
export function Picker({ orderId, groupId, setGroup }: { orderId: number; groupId?: string; setGroup?: (id: string) => void }) {
  const app = useApp();
  const groups = app.me.groups.filter((g) => app.orders.find((o) => o.id === orderId)?.groups.includes(g.id));
  return (
    <div className="picker">
      <label>
        Order
        <select value={orderId} onChange={(e) => app.showOrder(Number(e.target.value))}>
          {app.orders.map((o) => <option key={o.id} value={o.id}>#{o.id} {capital(o.product)}, {o.buyer}</option>)}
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

/** What happened on the order that day, oldest first, from the event log. */
export function Today({ items, day }: { items: TodayItem[] | null; day: string }) {
  if (items === null) return null; // not loaded, or it failed: the rest of the page still works
  const title = day === todayIndia() ? "What happened today" : `What happened on ${shortDate(day)}`;
  return (
    <section aria-labelledby="today-h">
      <h2 id="today-h" className="section-h" style={{ marginBottom: 8 }}>{title}</h2>
      {items.length === 0 ? <p className="soft">Nothing recorded yet.</p> : (
        <ol className="today">
          {items.map((x, i) => <li key={i}><time>{x.at}</time><span>{x.text}</span></li>)}
        </ol>
      )}
    </section>
  );
}
