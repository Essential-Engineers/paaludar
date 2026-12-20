import { capital, dayTitle, inr, n, plural, rs, shortDate } from "./format";
import { federationJobs, groupLine, leaderNow } from "./tasks";
import type { FederationView, LeaderView, Me, OrderSummary } from "./types";

// Jobs are carried out in the full dashboard until each one is rebuilt here.
const fullDashboard = (orderId: number) => `/dashboard?order=${orderId}`;

export function Picker(props: {
  me: Me;
  orders: OrderSummary[];
  orderId: number;
  setOrder: (id: number) => void;
  groupId?: string;
  setGroup?: (id: string) => void;
}) {
  const { me, orders, orderId } = props;
  const groups = me.groups.filter((g) => orders.find((o) => o.id === orderId)?.groups.includes(g.id));
  return (
    <div className="picker">
      <label>
        Order
        <select value={orderId} onChange={(e) => props.setOrder(Number(e.target.value))}>
          {orders.map((o) => (
            <option key={o.id} value={o.id}>#{o.id} {capital(o.product)}, {o.buyer}</option>
          ))}
        </select>
      </label>
      {props.setGroup && groups.length > 1 && (
        <label>
          Group
          <select value={props.groupId} onChange={(e) => props.setGroup?.(e.target.value)}>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}

function DayHead({ day, line }: { day: string; line: string }) {
  return (
    <div className="day">
      <h1>{dayTitle(day)}</h1>
      <p>{line}</p>
    </div>
  );
}

function dueLine(o: FederationView["order"]) {
  const left = o.days_left;
  const when = left > 1 ? `${left} days until it is due` : left === 1 ? "Due tomorrow" : left === 0 ? "Due today" : `${-left} days past the due date`;
  return `${capital(o.product)} for ${o.buyer}. ${when}.`;
}

export function FederationHome({ v, readOnly }: { v: FederationView; readOnly: boolean }) {
  const o = v.order, f = v.fulfilment;
  const jobs = readOnly ? [] : federationJobs(v);
  const [first, ...rest] = jobs;
  const owed = Math.max(f.accepted * o.price - v.buyer.paid, 0);
  const accepted = o.quantity ? Math.min(100, (f.accepted / o.quantity) * 100) : 0;
  return (
    <div className="home">
      <div className="home-main">
        <DayHead day={v.day} line={dueLine(o)} />

        {first ? (
          <section className="now yours" aria-labelledby="now-h">
            <p className="kick">Waiting on you</p>
            <h2 id="now-h">{first.what}</h2>
            {first.why && <p className="why">{first.why}</p>}
            <div className="btns"><a className="btn" href={fullDashboard(o.id)}>{first.label}</a></div>
          </section>
        ) : (
          <section className="now theirs" aria-labelledby="now-h">
            <p className="kick">{readOnly ? "You can see this order" : "Nothing is waiting on you"}</p>
            <h2 id="now-h">{o.started_on ? "The groups are at work." : "The order is being planned."}</h2>
          </section>
        )}

        {rest.length > 0 && (
          <section className="jobs" aria-labelledby="also-h">
            <h2 id="also-h" className="section-h">Also for you</h2>
            {rest.map((j) => (
              <div className="job" key={j.what}>
                <span className="what"><b>{j.what}</b>{j.why && <span>{j.why}</span>}</span>
                <a className="btn small" href={fullDashboard(o.id)}>{j.label}</a>
              </div>
            ))}
          </section>
        )}

        {v.groups.length > 0 && (
          <section aria-labelledby="groups-h">
            <h2 id="groups-h" className="section-h" style={{ marginBottom: 12 }}>Where each group stands</h2>
            <ol className="story">
              {v.groups.map((g) => (
                <li key={g.id}>
                  <span className="rail" aria-hidden="true"><span className={`dot${g.stage.who === "federation" ? " open" : ""}`} /><span className="line" /></span>
                  <p className="text"><b>{g.name}, {g.village}.</b> {groupLine(g)}</p>
                </li>
              ))}
            </ol>
          </section>
        )}
        {jobs.length > 0 && <p className="full-link">The buttons open the full dashboard while these screens are being rebuilt.</p>}
      </div>

      <aside className="home-side" aria-labelledby="order-h">
        <h2 id="order-h" className="section-h">The order so far</h2>
        <p className="big"><b>{n(f.accepted)}</b><span className="soft">of {plural(o.quantity, "piece")} accepted by the buyer</span></p>
        <div className="meter" role="img" aria-label={`${Math.round(accepted)} percent accepted`}><i style={{ width: `${accepted}%` }} /></div>
        <ul className="facts">
          <li><span>With groups, being made</span><span>{n(f.assigned)}</span></li>
          {f.uncovered > 0 && <li><span>Without a group yet</span><span>{n(f.uncovered)}</span></li>}
          <li><span>Buyer has paid</span><span>{inr(v.buyer.paid)}</span></li>
          {owed > 0 && <li><span>Due for accepted pieces</span><span>{inr(owed)}</span></li>}
          <li><span>Due date</span><span>{shortDate(o.due)}</span></li>
        </ul>
      </aside>
    </div>
  );
}

export function LeaderHome({ v, me }: { v: LeaderView; me: Me }) {
  const now = leaderNow(v), p = v.payout, g = v.group;
  const mine = p?.statements.find((x) => x.member === me.user.member_id);
  const made = v.members.reduce((sum, m) => sum + m.made, 0);
  return (
    <div className="home">
      <div className="home-main">
        <DayHead day={v.day} line={`${g.name}, ${g.village}. ${capital(v.order.product)} for ${v.order.buyer}.`} />

        <section className={`now ${now.yours ? "yours" : "theirs"}`} aria-labelledby="now-h">
          <p className="kick">{now.yours ? "Your turn" : "For now"}</p>
          <h2 id="now-h">{now.title}</h2>
          {p && v.stage.stage === "voting" && <p style={{ fontSize: 22, fontWeight: 800 }}>{p.vote.approvals} of {p.vote.eligible} approved</p>}
          {now.why && <p className="why">{now.why}</p>}
          {now.label && <div className="btns"><a className="btn" href={fullDashboard(v.order.id)}>{now.label}</a></div>}
        </section>

        {p && (
          <section aria-labelledby="pay-h">
            <h2 id="pay-h" className="section-h" style={{ marginBottom: 12 }}>Each member's pay</h2>
            <ul className="facts">
              {p.statements.map((x) => (
                <li key={x.member}>
                  <span className="person">{x.name}<small>{x.vote === "approve" ? "Approved" : x.vote ? "Disputed" : "Not voted yet"}</small></span>
                  <span>{rs(x.share_inr)}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      <aside className="home-side" aria-labelledby="group-h">
        <h2 id="group-h" className="section-h">Your group's order</h2>
        <p className="big"><b>{n(v.delivery?.accepted ?? made)}</b><span className="soft">{v.delivery ? `of ${n(v.delivery.sent)} accepted by the buyer` : `of ${n(g.share)} made so far`}</span></p>
        <ul className="facts">
          <li><span>Your group's share</span><span>{n(g.share)}</span></li>
          {p && <li><span>Pay for the members</span><span>{rs(p.inr.labour_pool)}</span></li>}
          {p && <li><span>To the group fund</span><span>{rs(p.inr.group_fund)}</span></li>}
          {mine && <li><span>Your own pay, for {n(mine.paid_pieces)} pieces</span><span>{rs(mine.share_inr)}</span></li>}
          <li><span>Due date</span><span>{shortDate(v.order.due)}</span></li>
        </ul>
      </aside>
    </div>
  );
}
