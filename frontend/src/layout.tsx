import { useApp } from "./appContext";
import { capital, dayTitle } from "./format";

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
