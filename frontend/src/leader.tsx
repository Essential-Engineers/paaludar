// The leader's home: what is happening now beside her group's figures, news about her members, the
// advance and photos to check, then each member, the ones who need something first. A side panel per member.

import { Cloth } from "./cloth";
import { useEffect, useState, type ReactNode } from "react";
import { api, post, send } from "./api";
import { useApp } from "./appContext";
import { capital, LANG, n, names, plural, roundName, rs, shortDate, byCall } from "./format";
import { Meter, OrderHead, Steps, Today } from "./layout";
import { leaderNow, type LeaderAct } from "./tasks";
import type { LeaderMember, LeaderView, MoveOptions, Notice, Statement, TodayItem } from "./types";
import { herAccount, herPay } from "./face";
import { LeaderMaterial, useLeaderChecks } from "./materials";
import { LeaderBrief } from "./requests";
import { Chip, Drawer, Facts, Field, useUi } from "./ui";

const need = (eligible: number) => Math.floor(eligible / 2) + 1;

function useActions(v: LeaderView) {
  const ui = useUi();
  const base = `/orders/${v.order.id}/groups/${v.group.id}`;
  const open = v.members.filter((m) => (m.assignment?.accepted ?? 0) > 0 && !m.handed_in);
  return {
    share: () => ui.act(() => post(`${base}/split`, { today: v.day }), byCall("Numbers suggested; members hear them on their calls", "Numbers suggested. Ask each member and record her answer")),
    adjust: () => {
      const proposed = v.members.filter((m) => m.assignment?.status === "proposed" && m.assignment.accepted == null);
      const total = proposed.reduce((a, m) => a + m.assignment!.proposed, 0);
      ui.ask({
        title: "Change numbers", wide: true,
        sub: `Move pieces between members who haven't answered yet. The total stays ${n(total)}, so the group still covers its share. ${byCall("Each member hears her new number on her call.", "Tell each member her new number.")}`,
        fields: <AdjustFields members={proposed} total={total} />,
        submit: "Save numbers",
        onSubmit: (x) => {
          const numbers = Object.fromEntries(proposed.map((m) => [m.id, +x[`m:${m.id}`]]));
          const sum = Object.values(numbers).reduce((a, b) => a + b, 0);
          if (sum !== total) throw new Error(`The numbers add up to ${n(sum)}; they must add up to ${n(total)}.`);
          return post(`${base}/split/adjust`, { numbers });
        },
      });
    },
    prepare: () => ui.ask({
      title: "Prepare the payout",
      sub: "The share kept in the group fund, after material and other costs. The group decides it; 10% is usual.",
      fields: <Field label="Group fund (%)"><input name="fund" type="number" min={0} max={50} step={1} required defaultValue={10} /></Field>,
      submit: "Prepare payout", done: "Shares worked out",
      onSubmit: (x) => post(`${base}/payout`, { fund_bp: Math.round(+x.fund * 100) }),
    }),
    startvote: () => ui.act(() => post(`${base}/payout/vote`), byCall("Vote started. Each member hears her pay on her call, or open her name to show her here", "Vote started. Open each member's name and hand her the phone")),
    seen: () => ui.act(() => post(`${base}/alerts/seen`, { day: v.day, keys: v.not_told.map((x) => x.key) }), "Marked as read"),
    advance: (yes: boolean) => ui.act(() => post(`${base}/advance/answer`, { accept: yes }), yes ? "Accepted the advance" : "Declined the advance"),
    handover: (m?: LeaderMember) => {
      if (!m && !open.length) return ui.toast("Everyone has handed in.");
      ui.ask({
        title: m?.handed_in ? `Count ${m.name}'s pieces again` : m ? `${m.name} hands in her pieces` : "Record a handover",
        sub: "Count what she brings and check each piece against the sample. You can count again until the delivery is closed.",
        fields: <>
          {!m && <Field label="Member"><select name="member">{open.map((x) => <option key={x.id} value={x.id}>{x.name}, agreed {n(x.assignment!.accepted)}, reported {n(x.made)}</option>)}</select></Field>}
          <Field label="Pieces handed in"><input name="handed_in" type="number" min={0} max={m?.assignment?.accepted ?? undefined} required defaultValue={m ? m.handed_in?.handed_in ?? m.made : undefined} /></Field>
          <Field label="Passed your check"><input name="passed" type="number" min={0} required defaultValue={m ? m.handed_in?.passed ?? m.made : undefined} /></Field>
          {v.order.checked && <Field label={<>Of the rest, spoiled by faulty material<span className="note">Not by her work: your group isn't charged for that material.</span></>}><input name="material" type="number" min={0} required defaultValue={m?.handed_in?.material_faults ?? 0} /></Field>}
        </>,
        submit: "Record handover", done: "Handover recorded",
        onSubmit: (x) => post(`/orders/${v.order.id}/handovers`, { member_id: m ? m.id : x.member, handed_in: +x.handed_in, passed: +x.passed, material_faults: +(x.material || 0) }),
      });
    },
    count: (m: LeaderMember) => ui.ask({
      title: `${m.name}'s count`,
      sub: `Pieces she finished on ${shortDate(v.day)}. This replaces any count for that day; the old one stays in the record.`,
      fields: <Field label="Pieces"><input name="made" type="number" min={0} max={Math.max((m.assignment?.accepted ?? 0) - m.made + (m.made_today ?? 0), 0)} required defaultValue={m.made_today ?? undefined} /></Field>,
      submit: "Save count",
      onSubmit: (x) => post(`/orders/${v.order.id}/checkins`, { member_id: m.id, day: v.day, made: +x.made, channel: "leader" }),
    }),
    away: (m: LeaderMember) => ui.ask({
      title: `${m.name} is away`, sub: "An absence she reported does not count against her record.",
      fields: <>
        <Field label="From"><input name="start" type="date" required defaultValue={v.day} /></Field>
        <Field label="Days"><input name="days" type="number" min={1} max={30} required defaultValue={1} /></Field>
        <Field label="Reason"><select name="reason"><option>illness</option><option>farm work</option><option>family event</option><option>other</option></select></Field>
      </>,
      submit: "Record absence",
      onSubmit: (x) => post(`/orders/${v.order.id}/absences`, { member_id: m.id, start: x.start, days: +x.days, reason: x.reason }),
    }),
    photo: (m: LeaderMember) => ui.ask({
      title: `Photo of ${m.name}'s piece`,
      sub: "One finished piece, laid flat, in daylight. The piece only: no faces or hands. Comparing it with the sample can take half a minute.",
      fields: <Field label="Photo"><input name="photo" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" required /></Field>,
      submit: "Send photo", busy: "Comparing with the sample", done: "Photo added to Photos to check",
      onSubmit: (_x, fd) => { const f = new FormData(); f.append("member_id", m.id); f.append("photo", fd.get("photo")!); return send(`/orders/${v.order.id}/photos`, f); },
    }),
    offer: (m: LeaderMember) => {
      const offer = m.calls.find((c) => c.flow === "offer")!;
      ui.ask({
        title: `Record ${m.name}'s answer`,
        sub: `Ask her before you record an answer. She can keep her current number of ${n(m.assignment?.accepted)} pieces.`,
        fields: <Field label="Her answer"><select name="accept" required defaultValue=""><option value="" disabled>Choose her answer</option>
          <option value="yes">Yes, add {n(offer.pieces)} pieces</option><option value="no">No, keep my current number</option></select></Field>,
        submit: "Record answer", done: "Answer recorded",
        onSubmit: (x) => post(`/transfers/${offer.ref}/respond`, { accept: x.accept === "yes", day: v.day }),
      });
    },
    answer: (m: LeaderMember) => {
      const as = m.assignment!, more = as.accepted != null;
      ui.ask({
        title: `Record ${m.name}'s answer`,
        sub: `Ask her in person or on the phone first. ${more ? `She agreed to ${n(as.accepted)} and is asked for ${n(as.proposed)} in all.` : `She is asked for ${n(as.proposed)} pieces.`} What she can't take is offered to others.`,
        fields: <Field label="How many will she make in all?"><input name="n" type="number" min={0} max={as.proposed} required defaultValue={as.proposed} /></Field>,
        submit: "Record answer", done: "Answer recorded",
        onSubmit: (x) => post(`/assignments/${as.id}/respond`, { accept: +x.n, day: v.day }),
      });
    },
    free: (m: LeaderMember) => {
      const as = m.assignment!, more = as.accepted != null;
      ui.ask({
        title: `Free ${m.name}'s ${n(as.proposed - (as.accepted ?? 0))} pieces?`,
        sub: more ? `Only the extra pieces: the ${n(as.accepted)} she agreed to stay hers.` : "Only when she can't be reached. Her pieces are offered to others in the group, and she is not in this order.",
        fields: <Field label="Why"><select name="why" required defaultValue=""><option value="" disabled>Choose one</option>
          <option value="no_answer">I phoned and went to see her, no answer</option><option value="away">She is away and can't be reached</option><option value="left">She has left the group</option></select></Field>,
        submit: "Free the pieces", done: byCall("Freed; the others are asked on their calls", "Freed. Ask the others and record their answers"),
        onSubmit: (x) => post(`/assignments/${as.id}/free`, { why: x.why, day: v.day }),
      });
    },
    move: async (m: LeaderMember) => {
      const url = `/orders/${v.order.id}/members/${encodeURIComponent(m.id)}/moves`;
      const o = await api<MoveOptions>(`${url}?day=${v.day}`).catch((e: Error) => { ui.toast(e.message, true); return null; });
      if (!o) return;
      if (!o.left) return ui.toast(o.offers.length ? "All she has left is already offered to others." : `${m.name} has no pieces left to make.`);
      ui.ask({
        title: `Give ${m.name}'s pieces to others`, wide: true,
        sub: `She has ${n(o.left)} left to make. Each one you ask says yes or no; until then the pieces stay with ${m.name}.`,
        fields: <MoveFields o={o} />, submit: "Go ahead", done: byCall("Saved. Anyone you asked answers on her call, or to you", "Saved. Record the answer of anyone you asked"),
        onSubmit: async (x) => {
          const offers: Record<string, number> = Object.fromEntries(o.people.map((p) => [p.id, +(x[`to:${p.id}`] || 0)]).filter(([, k]) => k)), back = +(x.back || 0);
          const total = Object.values(offers).reduce((a, b) => a + b, 0);
          if (!total && !back) throw new Error("Write how many pieces to give, and to whom.");
          if (total + back > o.left) throw new Error(`That is ${n(total + back)} pieces; she has only ${n(o.left)} left.`);
          if (back) await post(`${base}/give-back`, { member_id: m.id, pieces: back });
          if (total) await post(url, { offers, day: v.day });
        },
      });
    },
    unmove: (id: number) => ui.act(() => post(`/transfers/${id}/withdraw`), "Offer withdrawn"),
    giveback: () => ui.ask({
      title: `Give ${n(v.uncovered)} pieces back to the federation?`,
      sub: "Nobody in your group has these pieces. The federation can offer them to members of any group who are ahead.",
      submit: "Give them back", done: "Given back to the federation",
      onSubmit: () => post(`${base}/give-back`, {}),
    }),
    pass: (id: number) => ui.act(() => post(`/quality/${id}/decide`, { decision: "pass" }), "Passed"),
    rework: (id: number, name: string) => ui.ask({
      title: `Send ${name}'s piece back`, sub: "Say what she needs to fix. Your note is kept in the record.",
      fields: <Field label="What to fix"><textarea name="note" rows={3} required /></Field>,
      submit: "Send back for rework", done: "Sent back for rework",
      onSubmit: (x) => post(`/quality/${id}/decide`, { decision: "rework", note: x.note }),
    }),
    resolve: (st: Statement, name: string) => ui.ask({
      title: `Settle ${name}'s dispute`, sub: "Only after you have talked it through with her. The numbers stay as they are; your note is kept in the record.",
      fields: <Field label="What you agreed"><textarea name="note" rows={3} required /></Field>,
      submit: "Save settlement",
      onSubmit: (x) => post(`/payout-lines/${st.line}/resolve`, { note: x.note }),
    }),
  };
}

type Actions = ReturnType<typeof useActions>;

function MoveFields({ o }: { o: MoveOptions }) {
  const [vals, setVals] = useState<Record<string, number>>(() => Object.fromEntries(o.people.map((p) => [p.id, p.suggest])));
  const [back, setBack] = useState(0);
  const sum = Object.values(vals).reduce((a, b) => a + (b || 0), 0) + (back || 0);
  return (
    <div className="full">
      {o.people.length > 0 && <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Member</th><th className="r">Has</th><th className="r">Room for</th><th className="r">Ask her for</th></tr></thead>
          <tbody>{o.people.map((p) => (
            <tr key={p.id}><td>{p.name}{p.declined && <> <Chip>{p.has ? "Said no before" : "Not taking part so far"}</Chip></>}</td><td className="r">{n(p.has)}</td><td className="r">{n(p.room)}</td>
              <td className="r"><input className="num-in" name={`to:${p.id}`} type="number" min={0} max={o.left} aria-label={`Pieces to ask ${p.name} for`}
                value={vals[p.id]} onChange={(e) => setVals({ ...vals, [p.id]: +e.target.value })} /></td></tr>
          ))}</tbody>
        </table>
      </div>}
      {!o.people.length && <p>Nobody else in the group can be asked now.</p>}
      <Field label="Back to the federation, if your group can't make them"><input name="back" type="number" min={0} max={o.left} value={back} onChange={(e) => setBack(+e.target.value)} /></Field>
      <p className={sum > o.left ? "bad" : ""} aria-live="polite">{n(sum)} of {n(o.left)} pieces.{sum < o.left ? ` ${n(o.left - sum)} stay with ${o.name}.` : sum > o.left ? " That is too many." : ""}</p>
    </div>
  );
}

function AdjustFields({ members, total }: { members: LeaderMember[]; total: number }) {
  const [vals, setVals] = useState<Record<string, number>>(() => Object.fromEntries(members.map((m) => [m.id, m.assignment!.proposed])));
  const sum = Object.values(vals).reduce((a, b) => a + (b || 0), 0);
  const over = members.filter((m) => vals[m.id] > m.assignment!.capacity).length;
  return (
    <div className="full">
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Member</th><th className="r">Suggested</th><th className="r">Can make</th><th className="r">New number</th></tr></thead>
          <tbody>{members.map((m) => (
            <tr key={m.id}><td>{m.name}</td><td className="r">{n(m.assignment!.proposed)}</td><td className="r">{n(m.assignment!.capacity)}</td>
              <td className="r"><input className="num-in" name={`m:${m.id}`} type="number" min={0} required aria-label={`New number for ${m.name}`}
                value={vals[m.id]} onChange={(e) => setVals({ ...vals, [m.id]: +e.target.value })} /></td></tr>
          ))}</tbody>
        </table>
      </div>
      <p className={sum === total ? "" : "bad"} aria-live="polite">
        {sum === total ? `Adds up to ${n(total)}.` : `Adds up to ${n(sum)}; it must be ${n(total)} (${sum > total ? "take away" : "add"} ${n(Math.abs(sum - total))}).`}
        {sum === total && over > 0 && <span className="bad"> {plural(over, "member")} above what she can make by her measured rate.</span>}
      </p>
    </div>
  );
}

/** What a member's row says about her work or her pay. */
function memberLine(v: LeaderView, m: LeaderMember): string {
  const a = m.assignment, st = v.payout?.statements.find((x) => x.member === m.id);
  if (st) return `${rs(st.share_inr)} for ${plural(st.paid_pieces, "piece")}.`;
  if (m.handed_in) return `Handed in ${n(m.handed_in.handed_in)}, ${n(m.handed_in.passed)} passed.`;
  if (!a) return ["cost", "split", "approve", "brief", "share"].includes(v.stage.stage) ? "No number yet." : "Not in this order.";
  if (a.status === "proposed" && a.accepted == null) return `Asked for ${n(a.proposed)}.`;
  if (a.status === "declined" || !a.accepted) return a.status === "declined" ? "Not taking part." : "Her pieces went to others.";
  if (v.order.started_on && v.stage.step !== "members") return `Made ${n(m.made)} of ${n(a.accepted)}${m.made_today != null ? `, ${n(m.made_today)} today` : ""}.`;
  return `Agreed to ${n(a.accepted)}.`;
}

interface Flag { text: string; tone?: "good" | "bad"; rank: number } // 0 needs the leader, 1 waits on the member, 2 fine

function memberFlags(v: LeaderView, m: LeaderMember): Flag[] {
  const out: Flag[] = [];
  const st = v.payout?.statements.find((x) => x.member === m.id), pay = st?.payment?.status;
  if (pay === "failed") out.push({ text: "Payment failed", tone: "bad", rank: 0 });
  else if (pay) out.push(pay === "processed" ? { text: "Paid", tone: "good", rank: 2 } : { text: capital(pay), rank: 1 });
  else if (st?.vote === "dispute") out.push({ text: "Disputed", tone: "bad", rank: 0 });
  else if (st?.vote === "approve") out.push({ text: "Approved", tone: "good", rank: 2 });
  else if (st && v.payout!.status !== "draft") out.push({ text: st.heard ? "Heard it, not voted" : "Not heard yet", rank: 1 });
  if (!st && m.assignment?.status === "proposed") out.push({ text: m.assignment.accepted == null ? "Waiting for her yes" : `Asked for ${n(m.assignment.proposed - m.assignment.accepted)} more`, rank: 1 });
  if (m.pieces && !m.handed_in && !v.order.cancelled) {
    const q = m.pieces;
    if (q.first === "waiting" || (q.open && !q.note)) out.push({ text: "Photo to check", rank: 0 });
    else if (q.open) out.push({ text: "Sent back to fix", tone: "bad", rank: 0 });
    else if (q.first === null) out.push({ text: "First piece to check", rank: m.made ? 0 : 1 });
    else if (q.midway_due) out.push({ text: "Look at a few pieces", rank: 0 });
  }
  if (!m.handed_in && m.short > 0) out.push({ text: `${n(m.short)} behind`, tone: "bad", rank: 0 });
  const offer = m.calls.find((c) => c.flow === "offer");
  if (offer) out.push({ text: `Offered ${n(offer.pieces)} extra`, rank: 1 });
  if (m.away) out.push({ text: "Away", rank: 1 });
  if (m.unreached) out.push({ text: "Not reached", tone: "bad", rank: 0 });
  if (m.pin_locked) out.push({ text: "PIN locked", tone: "bad", rank: 0 });
  if (m.account.shared_with.length && !m.account.shared_allowed) out.push({ text: "Shared account", tone: "bad", rank: 0 });
  if (m.account.proposed) out.push({ text: "New account to confirm", rank: 1 });
  return out;
}

const noticeLine = (x: Notice) => x.kind === "away" ? `${x.name} will be away ${x.days === 1 ? "for a day" : `for ${x.days} days`} from ${shortDate(x.start!)} (${x.reason}).`
  : x.kind === "behind" ? `${x.name} is ${n(x.short)} pieces behind at her pace.`
  : x.kind === "caught_up" ? `${x.name} has caught up.` : `${x.name} was not reached on ${shortDate(x.day!)}: enter her answer or count for her.`;

export function LeaderHome({ v, today, picker }: { v: LeaderView; today: TodayItem[] | null; picker: ReactNode }) {
  const app = useApp(), a = useActions(v), checks = useLeaderChecks(v), now = leaderNow(v), p = v.payout, g = v.group, o = v.order;
  const [open, setOpen] = useState<string | null>(null);
  const member = v.members.find((m) => m.id === open);
  const mine = p?.statements.find((x) => x.member === app.me.user.member_id);
  const agreed = v.members.filter((m) => (m.assignment?.accepted ?? 0) > 0);
  const committed = agreed.reduce((x, m) => x + (m.assignment!.accepted ?? 0), 0), made = agreed.reduce((x, m) => x + m.made, 0);
  const adv = v.advance.advance;
  const run = (act: LeaderAct) => ({ share: a.share, adjust: a.adjust, handover: () => a.handover(), prepare: a.prepare, startvote: a.startvote, giveback: a.giveback, receive: () => checks.receive(), look: () => checks.look(), fixed: checks.fixed })[act]();
  const left = o.days_left != null ? `, ${plural(o.days_left, "working day")} left` : "";
  const rows = v.members.map((m) => ({ m, flags: memberFlags(v, m) }))
    .map((r) => ({ ...r, rank: Math.min(2, ...r.flags.map((f) => f.rank)) })).sort((x, y) => x.rank - y.rank);
  const sorted = new Set(rows.map((r) => r.rank)).size > 1;

  return (
    <div className="home">
      <OrderHead day={v.day} title={g.name} picker={picker}
        line={`${capital(o.product)} for ${o.buyer}${o.round > 1 ? ` (${roundName(o.round)})` : ""}${g.share ? `: your share is ${plural(g.share, "piece")}` : ""}, due ${shortDate(o.due)}${left}.`} />
      {o.cancelled ? <p className="cost-line low">This order was cancelled.</p> : <Steps steps={v.steps} at={[v.stage.step]} />}

      {!o.cancelled && agreed.length > 0 && <Cloth label={`${n(made)} of ${plural(committed, "piece")} made by ${plural(agreed.length, "member")}.`}
        bands={agreed.map((m) => ({ id: m.id, name: m.name, whole: m.assignment!.accepted!, text: `${n(m.handed_in?.passed ?? m.made)} of ${n(m.assignment!.accepted)}`, made: Math.min(m.assignment!.accepted!, m.handed_in?.passed ?? m.made), pace: !m.handed_in && m.short > 0 ? m.expected ?? undefined : undefined }))} />}

      <div className="cols">
        <div className="col-main">
          <section className={`now ${now.yours ? "yours" : "theirs"}`} aria-labelledby="now-h">
            <p className="kick">{now.yours ? "Your turn" : "For now"}</p>
            <h2 id="now-h">{now.title}</h2>
            {p && v.stage.stage === "voting" && (
              <div className="vote">
                <Meter part={p.vote.approvals} whole={p.vote.eligible} mark={need(p.vote.eligible)} label="" />
                <span><b>{p.vote.approvals} of {p.vote.eligible}</b> approved, {need(p.vote.eligible)} needed</span>
              </div>
            )}
            {now.why && <p className="why">{now.why}</p>}
            {(now.act || now.second) && (
              <div className="btns">
                {now.act && <button className="btn" onClick={() => run(now.act!)}>{now.label}</button>}
                {now.second && <button className={`btn${now.yours ? " ghost" : ""}`} onClick={() => run(now.second!.act)}>{now.second.label}</button>}
              </div>
            )}
          </section>

        <LeaderBrief orderId={o.id} groupId={g.id} waiting={v.stage.stage === "brief"} />

        <LeaderMaterial v={v} a={checks} />

        {v.not_told.length > 0 && (
          <section className="jobs" aria-labelledby="news-h">
            <h2 id="news-h" className="section-h">News about your members</h2>
            <p className="soft">{byCall("The morning call reads these to you. Mark them read and the call won't repeat them. It never says why someone is away.", "Mark them read once you know.")}</p>
            {v.not_told.map((x) => <div className="job" key={x.key}><span className="what"><b>{noticeLine(x)}</b></span></div>)}
            <div><button className="btn small" onClick={a.seen}>Mark as read</button></div>
          </section>
        )}

        {v.uncovered > 0 && v.stage.stage !== "nobody" && !v.delivery && !o.cancelled && (
          <div className="job"><span className="what"><b>{plural(v.uncovered, "piece")} of your share {v.uncovered === 1 ? "has" : "have"} nobody making {v.uncovered === 1 ? "it" : "them"}</b>
            <span>Members said fewer, and nobody had room. The federation can ask other groups.</span></span>
            <button className="btn small" onClick={a.giveback}>Give back</button></div>
        )}

        {adv && (
          <section aria-labelledby="adv-h" className="plan">
            <h2 id="adv-h" className="section-h">Advance for material</h2>
            <p>The federation lends {rs(adv.amount_inr)} for material now. It is repaid from the material cost taken out of the buyer's payment, so no member's share changes. Material for pieces never handed in stays owed by the group.</p>
            <p><b>{adv.status === "offered" ? "Waiting for your answer." : adv.status === "declined" ? "You declined it." : adv.paid === "processed" ? `Paid to the group's account ${adv.to}.`
              : adv.paid === "failed" ? `Not paid: ${adv.reason}. The federation can try again.` : "Being paid."}</b>
              {adv.repaid_inr != null && ` ${rs(adv.repaid_inr)} repaid from material; ${rs(adv.outstanding_inr)} outstanding.`}</p>
            {adv.status === "offered" && <div className="btns"><button className="btn ink" onClick={() => a.advance(true)}>Accept advance</button><button className="btn" onClick={() => a.advance(false)}>Decline</button></div>}
          </section>
        )}

        {v.photos.length > 0 && (
          <section aria-labelledby="ph-h">
            <h2 id="ph-h" className="section-h">Photos to check</h2>
            <p className="soft" style={{ margin: "4px 0 12px" }}>Each piece beside the buyer's sample, with what the computer noticed. It can miss things and never decides: look at both, then pass it or send it back.</p>
            <div className="checks">{v.photos.map((q) => (
              <article className="check" key={q.id}>
                <h3>{q.name || q.member}</h3>
                <div className="pair">
                  <figure><img src={`/orders/${o.id}/sample/photo`} alt="The buyer's sample" loading="lazy" /><figcaption>Sample</figcaption></figure>
                  <figure><img src={`/quality/${q.id}/photo`} alt={`${q.name || q.member}'s piece`} loading="lazy" /><figcaption>Her piece</figcaption></figure>
                </div>
                {q.flags.length > 0 && <ul className="plain-list">{q.flags.map((f, i) => <li key={i}>{f.area && f.area !== "all" ? <b>{capital(f.area)}: </b> : null}{f.detail}</li>)}</ul>}
                <div className="btns"><button className="btn ink" onClick={() => a.pass(q.id)}>Pass</button><button className="btn" onClick={() => a.rework(q.id, q.name || q.member)}>Send back for rework</button></div>
              </article>
            ))}</div>
          </section>
        )}
        </div>

        <aside className="col-side" aria-labelledby="group-h">
          <h2 id="group-h" className="section-h">Your group's order</h2>
          <p className="big"><b>{n(v.delivery?.accepted ?? made)}</b><span className="soft">{v.delivery ? `of ${n(v.delivery.sent)} pieces accepted by the buyer` : `made of ${n(committed || g.share)} ${committed ? "agreed" : "in your share"}`}</span></p>
          {p ? (
            <ul className="facts">
              <li><span>For accepted pieces</span><span>{rs(p.inr.received)}</span></li>
              <li><span>Less material</span><span>{rs(p.inr.material)}</span></li>
              <li><span>Less other costs</span><span>{rs(p.inr.overhead)}</span></li>
              <li><span>Less the group fund</span><span>{rs(p.inr.group_fund)}</span></li>
              <li className="total"><span>Shared by members</span><span>{rs(p.inr.labour_pool)}</span></li>
              {mine && <li><span>Your own pay, for {plural(mine.paid_pieces, "piece")}</span><span>{rs(mine.share_inr)}</span></li>}
            </ul>
          ) : (
            <ul className="facts">
              {g.share > 0 && <li><span>Your group's share</span><span>{n(g.share)}</span></li>}
              {v.members.some((m) => m.assignment) && <li><span>Members who said yes</span><span>{agreed.length} of {v.members.filter((m) => m.assignment).length}</span></li>}
            </ul>
          )}
          {!!p?.deductions.length && <p className="bad">The buyer held back {p.deductions.map((x) => `${rs(x.amount_inr)} (${x.reason})`).join(" and ")}, so these numbers are lower.{p.status === "draft" ? " Start the vote again when you have talked it through." : ""}</p>}
        </aside>
      </div>

      <section aria-labelledby="mem-h">
        <h2 id="mem-h" className="section-h">Members</h2>
        <p className="soft">{["vote", "paid"].includes(v.stage.step) ? "Open a member to see her statement, her vote and her payment."
          : v.stage.step === "making" ? "Open a member to enter her count, record an absence or log a handover." : "Open a member to see her number."}
          {sorted && " Members who still need something come first."}</p>
        {o.checked && !v.delivery && v.members.some((m) => m.pieces) && <div className="btns"><button className="btn small" onClick={checks.labels}>Labels for the bundles</button></div>}
        <ul className="lanes people">{rows.map(({ m, flags }) => (
          <li key={m.id}>
            <button onClick={() => setOpen(m.id)} aria-haspopup="dialog">
              <span className="lane-name"><b>{m.name}</b> {m.is_leader && <Chip>You</Chip>}</span>{" "}
              <span>{memberLine(v, m)}</span>{" "}
              <span className="chips">{flags.map((f) => <Chip key={f.text} tone={f.tone ?? (f.rank === 0 ? "yours" : undefined)}>{f.text}</Chip>)}</span>
            </button>
          </li>
        ))}</ul>
      </section>

      <Today items={today} day={v.day} />

      {member && <MemberDrawer v={v} m={member} a={a} checks={checks} close={() => setOpen(null)} />}
    </div>
  );
}

const CALL: Record<string, string> = { placing: "Calling", placed: "Calling now", answered: "Answered", missed: "Missed", skipped: "Not needed" };

function Payment({ p }: { p: NonNullable<Statement["payment"]> }) {
  if (p.status === "processed") return p.method === "cash" ? <>Paid in cash</> : <>Paid to {p.to}{p.ref ? `, reference ${p.ref}` : ""}</>;
  if (p.status === "failed") return <><span className="bad">Not paid</span>{p.reason ? `: ${p.reason}` : ""}</>;
  return p.by_hand ? <>The federation is paying her</> : <>On its way to {p.to}</>;
}

function MemberDrawer({ v, m, a, checks, close }: { v: LeaderView; m: LeaderMember; a: Actions; checks: ReturnType<typeof useLeaderChecks>; close: () => void }) {
  const app = useApp(), ui = useUi();
  const as = m.assignment, o = v.order, p = v.payout, st = p?.statements.find((x) => x.member === m.id);
  const canWork = (as?.accepted ?? 0) > 0 && !m.handed_in && o.status === "in_production", running = canWork && !o.cancelled;
  const asked = as?.status === "proposed" && !v.delivery, mine = app.me.user.role === "leader";
  const left = canWork ? as!.accepted! - m.made : 0;
  const [out, setOut] = useState<MoveOptions["offers"]>([]);
  useEffect(() => {
    if (!running) return;
    let live = true;
    api<MoveOptions>(`/orders/${o.id}/members/${encodeURIComponent(m.id)}/moves?day=${v.day}`).then((x) => live && setOut(x.offers), () => undefined);
    return () => { live = false; };
  }, [v, o.id, m.id, running]);
  const offer = m.calls.find((c) => c.flow === "offer");
  const CallButtons = app.extras.CallButtons;
  const c = m.call_tonight;
  const tonight = m.unreached ? <span className="bad">Not reached after every try</span>
    : !c ? "None" : c.status === "pending" ? (c.attempt > 1 ? `Trying again (try ${c.attempt})` : "At 7 pm") : (CALL[c.status] ?? c.status) + (c.note && c.status === "skipped" ? `: ${c.note}` : "");
  const notes: ReactNode[] = [];
  if (m.pin_locked) notes.push(<><span className="bad">Her PIN is locked</span> after wrong tries; set a new one with her under My group.</>);
  if (m.account.shared_with.length) notes.push(<>Same account as {names(m.account.shared_with)}{m.account.shared_allowed ? ", cleared by the federation." : <>. <span className="bad">Payment is held until the federation checks it.</span></>}</>);
  if (m.account.proposed) notes.push(<>A new account ({m.account.proposed}) waits for her yes, with her PIN{m.account.proposed_by_leader ? ", on the federation's phone, since you entered it" : ""}.</>);
  if (m.account.proposed_shared_with?.length) notes.push(<span className="bad">The proposed account is {names(m.account.proposed_shared_with)}'s.</span>);

  return (
    <Drawer title={<>{m.name}{m.is_leader && <> <Chip>You</Chip></>}</>} sub={`${LANG[m.language] || m.language}${byCall(" calls", "")}${m.account.to ? `. Paid to ${m.account.to}` : ""}`} onClose={close}>
      <div className="stack">
        {CallButtons && <CallButtons member={m} orderId={o.id} day={v.day} ringReal={!!app.me.ring_real} reload={ui.reload} />}
        {asked && mine && <>
          <button className="btn" onClick={() => a.answer(m)}>Record her answer, in person</button>
          <button className="btn" onClick={() => a.free(m)}>She can't be reached: free her pieces</button>
        </>}
        {offer && mine && <button className="btn" onClick={() => a.offer(m)}>Record her answer to the extra work, in person</button>}
        {running && mine && m.pieces && m.pieces.first !== "waiting" && <button className={`btn${m.pieces.first !== "passed" || m.pieces.open || m.pieces.midway_due ? " ink" : ""}`} onClick={() => checks.look(m)}>
          {m.pieces.first === "passed" ? (m.pieces.open ? "Check the mended pieces" : "Look at a few of her pieces") : m.pieces.first === "rework" ? "Check her first piece again" : "Check her first piece"}</button>}
        {mine && m.handed_in && !v.delivery && ["making", "inspect", "fixing", "receipt"].includes(v.stage.stage) && <button className="btn" onClick={() => a.handover(m)}>Count her pieces again</button>}
        {canWork && <>
          <button className="btn" onClick={() => a.handover(m)}>Record her handover</button>
          {running && <button className="btn" onClick={() => a.count(m)}>Enter her count for {shortDate(v.day)}</button>}
          {running && <button className="btn" onClick={() => a.away(m)}>Record an absence</button>}
          {running && mine && left > 0 && <button className="btn" onClick={() => a.move(m)}>Give her pieces to others</button>}
          {running && o.has_sample && <button className="btn" onClick={() => a.photo(m)}>Add a photo of her piece</button>}
        </>}
        {mine && st && !st.vote && p?.status === "voting" && !m.pin_locked && <button className="btn ink" onClick={() => herPay(ui, m.name, st.line)}>Show her pay, for her PIN and vote</button>}
        {mine && m.account.proposed && !m.account.proposed_by_leader && !m.pin_locked && <button className="btn" onClick={() => herAccount(ui, m.name, m.id)}>Confirm her new account, with her PIN</button>}
        {st?.vote === "dispute" && p?.status === "voting" && <button className="btn ink" onClick={() => a.resolve(st, m.name)}>Settle her dispute</button>}
      </div>
      {running && out.length > 0 && <><h3>Her pieces, offered to others</h3><ul className="rows">{out.map((x) => (
        <li key={x.id}><span>{n(x.pieces)} to <b>{x.name}</b>, no answer yet</span>{mine && <button className="btn small" onClick={() => a.unmove(x.id)}>Withdraw</button>}</li>
      ))}</ul></>}
      {offer && <><h3>Extra work offered</h3><p>Can she make {n(offer.pieces)} extra pieces{offer.giver ? `, taken over from ${offer.giver}` : ""}? Her current number stays the same until she agrees.</p></>}
      {as && <><h3>Her number</h3><Facts rows={[["Asked", n(as.proposed)], ["Agreed", as.accepted != null ? n(as.accepted) : "Not yet"], ["Could make by the due date", as.accepted == null ? n(as.capacity) : null]]} /></>}
      {(as?.accepted ?? 0) > 0 && o.started_on && <><h3>Progress</h3><Facts rows={[
        ["Made", `${n(m.made)} of ${n(as!.accepted)}`], ["Should be at by now", m.expected != null && running ? n(m.expected) : null],
        ["Behind", m.short > 0 ? <span className="bad">{n(m.short)} pieces at her pace</span> : null],
        [shortDate(v.day), m.made_today != null ? n(m.made_today) : null],
        ["Away", m.away ? `${m.away.reason}, ${plural(m.away.days, "day")} from ${shortDate(m.away.start)}` : null],
        ["Tonight's call", canWork ? byCall<ReactNode>(tonight, null) : null],
        ["Handed in", m.handed_in ? `${n(m.handed_in.handed_in)}, ${n(m.handed_in.passed)} passed` : null],
        ["Spoiled by the material", m.handed_in?.material_faults ? n(m.handed_in.material_faults) : null],
        ["First piece", m.pieces && !m.handed_in ? ({ passed: "Passed", rework: "Sent back", waiting: "Photo waits for you" } as Record<string, string>)[m.pieces.first ?? ""] ?? "Not checked yet" : null],
        ["To fix", m.pieces?.open ? m.pieces.note : null], ["Label for her bundle", m.pieces?.label]]} /></>}
      {st && <><h3>Her pay</h3><Facts rows={[["Made", n(st.made)], ["Paid for", n(st.paid_pieces)], ["Share", rs(st.share_inr)],
        ["Vote", st.vote === "approve" ? <Chip tone="good">Approved</Chip> : st.vote === "dispute" ? <Chip tone="bad">Disputed</Chip> : st.heard ? "Heard it, not voted" : "Not heard yet"],
        ["Payment", st.payment ? <Payment p={st.payment} /> : null]]} /></>}
      {notes.length > 0 && <><h3>Account</h3>{notes.map((x, i) => <p key={i}>{x}</p>)}</>}
    </Drawer>
  );
}
