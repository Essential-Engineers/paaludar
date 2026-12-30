// The office bearer's order home, in the order she needs it: where the order is, her next job and the
// main figures, each group's progress, then what happened and the order's tools. A side panel per group.

import { cameBack, payByHand } from "./paying";
import { useEffect, useState, type ReactNode } from "react";
import { api, post, send } from "./api";
import { useApp } from "./appContext";
import { capital, inr, n, names, plural, roundName, RUPEES, rs, rupeeValue, shortDate, toPaise, todayIndia, byCall } from "./format";
import { Meter, OrderHead, Steps, Today } from "./layout";
import { Cloth, type Band } from "./cloth";
import { federationJobs, groupLine, groupProgress, groupsByNeed, room, sharedSets, type Job } from "./tasks";
import type { FedGroup, FederationView, Quote, SharedAccount, TodayItem } from "./types";
import { BuyerReports, FederationMaterial, ReceiptLabels, tagged, useMaterialActions } from "./materials";
import { FederationBrief, SheetOnly } from "./requests";
import { Chip, Drawer, Facts, Field, useUi } from "./ui";

function dueLine(o: FederationView["order"]) {
  if (o.cancelled) return `${plural(o.quantity, "piece")} at ${rs(o.price_inr)}. Cancelled.`;
  const left = o.days_left;
  const when = left == null ? "" : left > 1 ? `, ${left} working days left` : left === 1 ? ", one working day left" : ", no working days left";
  return `${plural(o.quantity, "piece")} at ${rs(o.price_inr)}, due ${shortDate(o.due)}${when}.`;
}

/** Every change the office bearer can make on this screen. */
function useActions(v: FederationView) {
  const ui = useUi(), app = useApp(), o = v.order, mat = useMaterialActions(v);
  const base = `/orders/${o.id}`;
  return {
    mat,
    receipt: (g: FedGroup) => ui.ask({
      title: `Buyer's receipt for ${g.name}`,
      sub: `The group handed in ${n(g.passed)} pieces that passed its own check. Members are paid for the pieces the buyer accepts.${room(v, g) < g.passed ? ` The order has room for ${n(room(v, g))} from this group.` : ""}`,
      fields: <>
        <Field label="Day received"><input name="day" type="date" required defaultValue={v.day} /></Field>
        <Field label="Pieces sent"><input name="sent" type="number" min={0} required defaultValue={g.passed} /></Field>
        <Field label="Accepted by the buyer"><input name="accepted" type="number" min={0} required defaultValue={Math.min(g.passed, room(v, g))} /></Field>
        <Field label="Buyer's reference (optional)"><input name="ref" /></Field>
        <ReceiptLabels g={g} />
      </>,
      submit: "Record receipt", done: `Recorded ${g.name}'s receipt`,
      onSubmit: (x) => post(`${base}/groups/${g.id}/receipt`, { day: x.day, sent: +x.sent, accepted: +x.accepted, buyer_ref: x.ref || null, tagged: tagged(x) }),
    }),
    closedel: (g: FedGroup) => {
      const last = v.groups.every((x) => x.id === g.id || x.delivery?.closed);
      const left = v.fulfilment.outstanding;
      ui.ask({
        title: `Close ${g.name}'s delivery`,
        sub: `${last && left ? `The buyer still needs ${n(left)} pieces. Closing this last group marks the order as partly delivered. ` : ""}Closing locks the group's numbers and updates members' rates. The leader can then prepare the payout.`,
        submit: "Close delivery", done: "Closed",
        onSubmit: () => post(`${base}/groups/${g.id}/close`),
      });
    },
    release: (g: FedGroup) => {
      const p = g.payout!, go = () => post(`${base}/groups/${g.id}/payout/release`);
      if (!p.by_hand) return ui.act(go, `Released ${g.name}'s pay`);
      ui.ask({
        title: `Release ${g.name}'s pay`,
        sub: <>No money moves from this site. You then pay each member from the federation's own bank or UPI app, and record each payment here.
          {p.in_person.length > 0 && <> {names(p.in_person)} voted on a leader's or office bearer's phone, not on a call. Speak to one or two of them yourself before you release.</>}</>,
        submit: "Release pay", done: "Released. Now make the payments", onSubmit: go,
      });
    },
    byhand: (g: FedGroup) => payByHand(ui, g, o.id, v.day),
    retry: (line: number, name: string) => ui.act(async () => {
      const r = await post<{ payment: { status: string; reason?: string | null; by_hand: boolean } | null }>(`/payout-lines/${line}/retry`);
      if (r.payment?.status === "processing" && r.payment.by_hand) return ui.toast(`${name} is back in the payments to make`);
      if (r.payment?.status !== "failed") return ui.toast(`${name} has been paid`);
      ui.toast(`The payment to ${name} failed again${r.payment.reason ? `: ${r.payment.reason}` : ""}`, true);
    }),
    fund: (g: FedGroup) => ui.act(() => post(`${base}/groups/${g.id}/payout/retry-fund`), "Tried the group fund again"),
    advretry: (g: FedGroup) => ui.act(() => post(`${base}/groups/${g.id}/advance/retry`), "Tried the advance again"),
    advance: (g: FedGroup) => ui.ask({
      title: `Advance for ${g.name}`,
      sub: `Money for material now, paid to the group's account once its leader says yes. It is repaid from the material cost in the buyer's payment, so members' shares don't change. At most ${rs(g.advance.cap_inr)}.`,
      fields: <Field label="Amount (₹)"><input name="amount" {...RUPEES} defaultValue={g.advance.cap_inr} /></Field>,
      submit: "Offer advance", done: "Offered; waiting for the leader",
      onSubmit: (x) => post(`${base}/groups/${g.id}/advance`, { amount: toPaise(x.amount) }),
    }),
    deduct: (g: FedGroup) => ui.ask({
      title: `The buyer paid less for ${g.name}`,
      sub: "What the buyer held back for this group's pieces. Its payout is worked out again and its members vote on the new numbers; votes on the old ones are dropped.",
      fields: <>
        <Field label="Amount held back (₹)"><input name="amount" {...RUPEES} /></Field>
        <Field label="Why"><textarea name="reason" rows={2} required placeholder="Late delivery penalty, per the buyer's note" /></Field>
      </>,
      submit: "Record deduction", done: "Recorded. The leader starts the vote again on the new numbers",
      onSubmit: (x) => post(`${base}/groups/${g.id}/buyer-deduction`, { amount: toPaise(x.amount), reason: x.reason }),
    }),
    account: (member: string, name: string) => ui.ask({
      title: `Correct ${name}'s account`,
      sub: "Read it back to her before you save. Nothing is paid there until she says yes, with her PIN. Then try the payment again.",
      fields: <>
        <Field label="Her UPI ID"><input name="upi_id" autoComplete="off" placeholder="name@bank" /></Field>
        <Field label="Or her bank account number"><input name="bank_account" inputMode="numeric" autoComplete="off" /></Field>
        <Field label="Bank IFSC, with the account"><input name="ifsc" autoComplete="off" maxLength={11} /></Field>
      </>,
      submit: "Save", done: "Saved. She confirms it on her next call",
      onSubmit: (x) => api(`/members/${encodeURIComponent(member)}/payout-account`, { method: "PUT",
        body: { upi_id: x.upi_id.trim() || null, bank_account: x.bank_account.trim() || null, ifsc: x.ifsc.trim() || null } }),
    }),
    giveback: (g: FedGroup) => ui.act(() => post(`${base}/groups/${g.id}/give-back`, {}), "The pieces are in the reserve"),
    nextround: () => {
      let made = 0;
      ui.ask({
        title: `Open a ${roundName(v.family.round + 1)} for ${plural(v.family.missing, "piece")}`,
        sub: "Same product, price and approved sample, with its own split across the groups. The buyer keeps one page and one account of money. A group that was not in the first round needs a copy of the sample from you.",
        fields: <Field label="New date, agreed with the buyer"><input name="due" type="date" required min={v.day} /></Field>,
        submit: "Open the round", done: "Round opened. Split it across the groups next",
        onSubmit: async (x) => { made = (await post<{ order: number }>(`${base}/next-round`, { due: x.due, day: v.day })).order; await app.refresh(); },
        after: () => app.showOrder(made),
      });
    },
    cancel: () => ui.ask({
      title: o.status === "partial" ? "End this order without the missing pieces" : "Cancel this order",
      sub: <>{o.status === "in_production" && "Ask the leaders first, and have them enter tonight's counts: a group with no pieces reported stops at once. Finished pieces are still handed in, received by the buyer and paid for. "}
        This can't be undone. The buyer reads the reason on their page. They have paid {inr(v.buyer.paid)}{v.buyer.for_accepted ? `, and accepted pieces worth ${inr(v.buyer.for_accepted - v.buyer.deducted)}` : ""}.{v.material?.spent ? ` Material bought so far cost ${inr(v.material.spent)}.` : ""}</>,
      fields: <>
        <Field label="Who is ending it?"><select name="by" required defaultValue=""><option value="" disabled>Choose one</option><option value="buyer">The buyer</option><option value="federation">We can't deliver</option></select></Field>
        <Field label="Reason"><textarea name="reason" rows={2} maxLength={300} required /></Field>
        <Field label={<>Already spent on material and work, beyond accepted pieces (₹)<span className="note">Only if the buyer ends it: the terms let you keep this from the deposit.</span></>}><input name="kept" {...RUPEES} defaultValue="0" /></Field>
      </>,
      submit: o.status === "partial" ? "End the order" : "Cancel the order", dismiss: "Keep the order", done: "Cancelled",
      onSubmit: (x) => post(`${base}/cancel`, { by: x.by, reason: x.reason, kept: toPaise(x.kept) }),
      after: () => void app.refresh(),
    }),
    refund: () => ui.ask({
      title: "Record the refund", sub: `${inr(v.family.money.owed_back)} is due back to the buyer. Paaludar moves no money: pay it from the federation's bank account, then write the reference here.`,
      fields: <>
        <Field label="Amount (₹)"><input name="amount" {...RUPEES} defaultValue={rupeeValue(v.family.money.owed_back)} /></Field>
        <Field label="Bank reference"><input name="ref" required placeholder="UTR number" /></Field>
      </>,
      submit: "Record refund",
      onSubmit: (x) => post(`${base}/refunds`, { amount: toPaise(x.amount), ref: x.ref, day: v.day > todayIndia() ? todayIndia() : v.day }),
    }),
    allow: (a: SharedAccount) => ui.ask({
      title: `Clear ${a.name}'s account`,
      sub: `It is also ${names(a.shared_with)}'s account, so payments to it are held. Clear it only after checking, for example that it is one household's account. It needs clearing again if anyone else is added or it changes.`,
      fields: <Field label="What you checked"><textarea name="note" rows={3} required /></Field>,
      submit: "Clear account", done: "Cleared; payments to it can go ahead",
      onSubmit: (x) => post(`/members/${encodeURIComponent(a.member)}/shared-account/allow`, { note: x.note }),
    }),
    pay: () => ui.ask({
      title: "Buyer's payments",
      sub: v.buyer.payments.length
        ? `Recorded: ${v.buyer.payments.map((x) => `${x.refund ? "refund of " : ""}${rs(x.amount_inr.replace("-", ""))} (${x.ref}, ${shortDate(x.day)})`).join("; ")}.`
        : "Nothing recorded yet. No pay is released before the buyer pays.",
      fields: <>
        <Field label="Amount (₹)"><input name="amount" {...RUPEES} /></Field>
        <Field label="Bank reference"><input name="ref" required placeholder="UTR number" /></Field>
      </>,
      submit: "Record payment",
      onSubmit: (x) => post(`${base}/buyer-payments`, { amount: toPaise(x.amount), ref: x.ref, day: v.day }),
    }),
    sample: () => ui.ask({
      title: "Buyer's sample",
      sub: "The sample the buyer approved. Leaders check members' pieces against it.",
      fields: <>
        {o.has_sample && <img className="sample" src={`${base}/sample/photo?t=${Date.now()}`} alt="The sample the buyer approved" />}
        <Field label={o.has_sample ? "Replace with" : "Photo of the sample"}><input name="photo" type="file" accept="image/jpeg,image/png,image/webp" required /></Field>
      </>,
      submit: o.has_sample ? "Replace sample" : "Upload sample", done: "Sample saved",
      onSubmit: (_x, fd) => { const f = new FormData(); f.append("photo", fd.get("photo")!); return send(`${base}/sample`, f); },
    }),
    offers: () => {
      const { day, revision, offers } = v.reserve_plan;
      const total = offers.reduce((a, x) => a + x.reserve_pieces, 0);
      ui.ask({
        title: `Offer ${plural(total, "piece")} from the reserve`,
        sub: "Only members who agree get extra work. Pieces they decline stay in the reserve.",
        fields: <ul className="plain-list">{v.groups.map((g) => {
          const mine = offers.filter((x) => x.group === g.id);
          if (!mine.length) return null;
          return <li key={g.id}><b>{g.name}</b>: {n(mine.reduce((a, x) => a + x.reserve_pieces, 0))} for delivery.
            <span className="soft"> Members are asked to make {n(mine.reduce((a, x) => a + x.pieces, 0))}, with extras for expected rejects.</span></li>;
        })}</ul>,
        submit: "Approve offers", done: "Offers ready for members to answer",
        onSubmit: () => post(`${base}/reserve/release`, { day, revision, offers }),
      });
    },
    withdraw: () => ui.ask({
      title: "Withdraw unanswered offers?",
      sub: `This frees ${n(v.reserve_plan.pending)} pieces for new offers. Work already accepted stays with the members who agreed to it.`,
      submit: "Withdraw offers", done: "Unanswered offers withdrawn",
      onSubmit: () => post(`${base}/reserve/withdraw`, v.reserve_plan.pending_ids),
    }),
    recost: () => ui.ask({
      title: "Cost again", sub: "With a different wage or margin.",
      fields: <>
        <Field label="A day's wage (₹)"><input name="wage" {...RUPEES} defaultValue={v.quote ? rupeeValue(v.quote.daily_wage) : "400"} /></Field>
        <Field label="Margin (%)"><input name="margin" type="number" min={0} max={100} required defaultValue={10} /></Field>
      </>,
      submit: "Work out the cost", done: "Costed",
      onSubmit: (x) => post(`${base}/quote`, { daily_wage: toPaise(x.wage), margin_bp: Math.round(+x.margin * 100) }),
    }),
    split: () => ui.act(() => post(`${base}/split`, { today: v.day }), "Split proposed"),
    approve: () => ui.act(() => post(`${base}/split/approve`), "Split approved"),
    update: () => ui.sheet("Update for the buyer",
      "A short progress message from the numbers so far. Nothing is sent: read it, edit it, then send it from your phone or email.",
      <BuyerUpdate orderId={o.id} day={v.day} />),
    track: () => ui.sheet("Buyer's tracking link",
      "A private, read-only page for the buyer: progress, their receipts and payments, and how many women made the order. It never shows names, groups, members' pay or your costs.",
      <TrackingLinks orderId={o.id} />),
    calls: () => ui.sheet(`Calls on ${shortDate(v.day)}`, "Members' evening calls for this order. Leaders' morning calls are not counted here.", <Calls v={v} />),
  };
}

type Actions = ReturnType<typeof useActions>;

function runJob(a: Actions, j: Job) {
  switch (j.act) {
    case "receipt": return a.receipt(j.group!);
    case "closedel": return a.closedel(j.group!);
    case "pay": return a.pay();
    case "release": return a.release(j.group!);
    case "byhand": return a.byhand(j.group!);
    case "retry": return a.retry(j.line!, j.name!);
    case "fund": return a.fund(j.group!);
    case "advretry": return a.advretry(j.group!);
    case "allow": return a.allow(j.account!);
    case "offers": return a.offers();
    case "sample": return a.sample();
    case "account": return a.account(j.member!, j.name!);
    case "giveback": return a.giveback(j.group!);
    case "nextround": return a.nextround();
    case "refund": return a.refund();
    case "matlist": return a.mat.list();
    case "matbuy": return a.mat.buy();
    case "matsend": return a.mat.send(j.group!.id);
    case "inspect": return a.mat.inspect(j.group!);
    case "report": return a.mat.answer(j.report!);
  }
}

/** The order's cloth: each group's share, then what no group has. */
function bands(v: FederationView): Band[] {
  const none = v.fulfilment.uncovered;
  return [
    ...v.groups.map((g) => ({ id: g.id, name: g.name.replace(/ SHG$/, ""), whole: g.share, made: Math.min(g.share, g.made), taken: Math.min(g.share, g.delivery?.accepted ?? 0),
      text: g.delivery ? `${n(g.delivery.accepted)} accepted` : `${n(g.made)} made`,
      pace: g.stage.stage === "making" && g.short > 0 ? g.expected : undefined })),
    ...(none > 0 ? [{ id: "none", name: "No group yet", whole: none, made: 0, none: true, text: plural(none, "piece") }] : []),
  ];
}

export function FederationHome({ v, today, picker }: { v: FederationView; today: TodayItem[] | null; picker: ReactNode }) {
  const app = useApp(), ui = useUi(), a = useActions(v), o = v.order, f = v.fulfilment, ro = app.readOnly;
  const [open, setOpen] = useState<string | null>(null);
  const jobs = ro || v.stage ? [] : federationJobs(v);
  const [first, ...rest] = jobs;
  const owed = v.buyer.balance, fam = v.family, gone = fam.cancelled;
  const group = v.groups.find((g) => g.id === open);
  const calls = Object.values(v.calls_tonight).reduce((x, y) => x + y, 0);
  const ob = app.me.user.role === "office_bearer";
  const marks = [v.groups.some((g) => g.stage.stage === "making" && g.short > 0) && "where the group should be by now",
    v.groups.some((g) => ["voting", "release"].includes(g.stage.stage)) && "votes needed"].filter(Boolean) as string[];
  const planShown = !v.stage && f.outstanding > 0 && o.status !== "partial" && !gone;

  return (
    <div className="home">
      <OrderHead day={v.day} title={`${capital(o.product)} for ${o.buyer}${o.round > 1 ? `, ${roundName(o.round)}` : ""}`} line={dueLine(o)} picker={picker} />
      {gone ? <p className="cost-line low"><b>{gone.by === "buyer" ? "Cancelled by the buyer" : "Cancelled by the federation"} on {shortDate(gone.at)}.</b> Reason: {gone.reason.replace(/[.\s]+$/, "")}.{gone.settled ? "" : " Finished pieces are still being received and paid for."}</p>
        : <Steps steps={v.steps} at={v.stage ? [v.stage.step] : v.groups.map((g) => g.stage.step)} count={!v.stage} />}
      {fam.rounds.length > 1 && <p className="soft">Rounds of this order: {fam.rounds.map((r, i) => <span key={r.id}>{i > 0 && ", "}{r.id === o.id ? <b>#{r.id}</b> : <button className="as-link" onClick={() => app.showOrder(r.id)}>#{r.id}</button>} ({plural(r.quantity, "piece")})</span>)}. {gone ? "" : fam.missing ? `${n(fam.missing)} still missing in all.` : fam.rounds.some((r) => r.status === "cancelled") ? "The rest was cancelled." : "The buyer has every piece."}</p>}

      {!v.stage && !gone && <Cloth bands={bands(v)} label={`The buyer has accepted ${n(f.accepted)} of ${plural(o.quantity, "piece")}. ${v.groups.map((g) => `${g.name}: ${n(g.made)} made of ${n(g.share)}`).join(". ")}.`} />}

      <div className="cols">
        <div className="col-main">
          {v.stage && <Planning v={v} a={a} ro={ro} />}

          {!v.stage && (first ? (
            <section className="now yours" aria-labelledby="now-h">
              <p className="kick">Waiting on you</p>
              <h2 id="now-h">{first.what}</h2>
              {first.why && <p className="why">{first.why}</p>}
              <div className="btns"><button className="btn" onClick={() => runJob(a, first)}>{first.label}</button>
                {first.second && <button className="btn ghost" onClick={() => runJob(a, { ...first, act: first.second!.act })}>{first.second.label}</button>}</div>
            </section>
          ) : (gone?.settled || !v.groups.every((g) => g.stage.stage === "brief")) && (
            <section className="now theirs" aria-labelledby="now-h">
              <p className="kick">{ro ? "Read only" : "Nothing is waiting on you"}</p>
              <h2 id="now-h">{gone ? (gone.settled ? "This order is over." : "Leaders are collecting the finished pieces.") : o.status === "partial" ? `The groups are done, ${plural(f.outstanding, "piece")} short.`
                : !f.outstanding ? "The buyer has accepted the whole order." : "The groups are at work."}</h2>
              <p className="why">{ro ? "You can see everything here; the federation's office bearers make the changes."
                : gone ? (v.buyer.for_accepted ? "Work that the buyer accepted is still voted on and paid." : "Nothing more to do; the record stays here.") : o.status === "partial" ? `${fam.rounds[fam.rounds.length - 1].id === o.id ? "The federation agrees with the buyer how to handle the rest." : fam.missing ? "The missing pieces are in a later round." : "The later round is over."} Group payouts go ahead for accepted work.` : "Open a group for its details."}</p>
            </section>
          ))}

          {!gone && v.groups.some((g) => g.stage.stage === "brief") && <FederationBrief orderId={o.id} ro={ro} />}

          {rest.length > 0 && (
            <section className="jobs" aria-labelledby="also-h">
              <h2 id="also-h" className="section-h">Also for you</h2>
              {rest.map((j, i) => (
                <div className="job" key={i}>
                  <span className="what"><b>{j.what}</b>{j.why && <span>{j.why}</span>}</span>
                  {j.second && <button className="btn small" onClick={() => runJob(a, { ...j, act: j.second!.act })}>{j.second.label}</button>}
                  <button className="btn small" onClick={() => runJob(a, j)}>{j.label}</button>
                </div>
              ))}
            </section>
          )}
          {!v.stage && v.material && <FederationMaterial v={v} a={a.mat} ro={ro} />}
          <BuyerReports v={v} a={a.mat} ro={ro} />
        </div>

        <aside className="col-side" aria-labelledby="order-h">
          <h2 id="order-h" className="section-h">The order so far</h2>
          <p className="big"><b>{n(f.accepted)}</b><span className="soft">of {plural(o.quantity, "piece")} accepted by the buyer</span></p>
          <ul className="facts">
            {f.assigned > 0 && !gone && <li><span>With groups, being made</span><span>{n(f.assigned)}</span></li>}
            {f.uncovered > 0 && !v.stage && !gone && o.status !== "partial" && <li><span>Without a group yet</span><span>{n(f.uncovered)}</span></li>}
            {owed > 0 ? <li><span>Buyer owes{gone?.kept ? "" : " for accepted pieces"}</span><span>{inr(owed)}</span></li> : <li><span>Buyer has paid</span><span>{inr(v.buyer.paid)}</span></li>}
          </ul>
          <details className="more">
            <summary>All figures</summary>
            <ul className="facts">
              {f.sent > 0 && <li><span>Sent to the buyer</span><span>{n(f.sent)}</span></li>}
              {f.rejected > 0 && <li><span>Rejected by the buyer</span><span>{n(f.rejected)}</span></li>}
              {o.reserve > 0 && <li><span>Held in reserve</span><span>{n(f.reserve)}</span></li>}
              {v.buyer.deducted > 0 && <li><span>Held back by the buyer</span><span>{inr(v.buyer.deducted)}</span></li>}
              {v.buyer.kept > 0 && <li><span>Kept from the deposit</span><span>{inr(v.buyer.kept)}</span></li>}
              {v.buyer.owed_back > 0 && <li><span>To pay back to the buyer</span><span>{inr(v.buyer.owed_back)}</span></li>}
              {owed > 0 && <li><span>Buyer has paid</span><span>{inr(v.buyer.paid)}</span></li>}
              <li><span>Order value</span><span>{inr(o.value)}</span></li>
              {o.trade_label && <li><span>Made by members in</span><span>{o.trade_label}</span></li>}
            </ul>
          </details>
        </aside>
      </div>

      {!v.stage && v.groups.length > 0 && (
        <section aria-labelledby="groups-h">
          <h2 id="groups-h" className="section-h">Where each group stands</h2>
          {planShown && <p className="soft">{f.assigned > 0 && `${n(f.assigned)} pieces are with groups, waiting for a receipt. `}{f.uncovered ? `${n(f.uncovered)} still need a group.` : "Every piece has a group."}
            {v.reserve_plan.pending ? ` Members are considering offers for ${n(v.reserve_plan.pending)} reserve pieces.` : ""}
            {!v.reserve_plan.offers.length && !v.reserve_plan.pending && f.reserve ? " Offers need members ahead of schedule, with time left to make and check the pieces." : ""}</p>}
          <ul className="lanes">
            {groupsByNeed(v.groups).map((g) => {
              const p = groupProgress(g);
              if (gone && g.stage.stage === "making") Object.assign(p, { part: g.made, whole: g.made, mark: undefined, text: `${plural(g.made, "piece")} finished`, status: "Handing in", tone: undefined });
              return (
                <li key={g.id}>
                  <button onClick={() => setOpen(g.id)} aria-haspopup="dialog">
                    <span className="lane-name"><b>{g.name}</b> <span className="soft">{g.village}</span></span>{" "}
                    <span className="lane-bar"><Meter part={p.part} whole={p.whole} mark={p.mark} label="" /><span>{p.text}</span></span>{" "}
                    <Chip tone={p.tone === "yours" && ro ? undefined : p.tone}>{p.status}</Chip>
                  </button>
                </li>
              );
            })}
          </ul>
          {marks.length > 0 && <p className="key soft"><i aria-hidden="true" />{capital(marks.join(", or "))}</p>}
          {planShown && ob && v.reserve_plan.pending > 0 && <div className="btns"><button className="btn small" onClick={a.withdraw}>Withdraw unanswered offers</button></div>}
        </section>
      )}

      <div className="cols">
        <div className="col-main"><Today items={today} day={v.day} /></div>
        <section className="col-side" aria-labelledby="tools-h">
          <h2 id="tools-h" className="section-h">Order tools</h2>
          <ul className="tools">
            <li><button onClick={a.pay} disabled={ro}><b>Buyer's payments</b><span>{plural(v.buyer.payments.length, "payment")} recorded, {rs(v.buyer.paid_inr)}</span></button></li>
            <li><button onClick={a.sample} disabled={ro}><b>Buyer's sample</b><span>{o.has_sample ? "Uploaded" : "Not uploaded yet"}</span></button></li>
            <li><button onClick={() => ui.sheet("Order sheet", "What the buyer wants, word for word. Leaders see it without the price and terms.", <SheetOnly orderId={o.id} />)}><b>Order sheet</b><span>What the buyer asked for</span></button></li>
            {ob && <li><button onClick={a.track}><b>Buyer's tracking link</b><span>A private page for the buyer</span></button></li>}
            {ob && fam.can_cancel && <li><button onClick={a.cancel}><b>{o.status === "partial" ? "End the order here" : "Cancel the order"}</b><span>{o.status === "partial" ? "The buyer doesn't want the missing pieces" : "The buyer changed plans, or you can't deliver"}</span></button></li>}
            {o.started_on && !gone && !ro && fam.rounds[fam.rounds.length - 1].id === o.id && <li><button onClick={a.update}><b>Update for the buyer</b><span>Draft a progress message</span></button></li>}
            {o.started_on && byCall(true, false) && <li><button onClick={a.calls}><b>Calls on {shortDate(v.day)}</b><span>{calls} scheduled{v.unreached.length ? `, ${v.unreached.length} not reached` : ""}</span></button></li>}
          </ul>
        </section>
      </div>

      {group && <GroupDrawer g={group} a={a} ro={ro} close={() => setOpen(null)} />}
    </div>
  );
}

function QuoteList({ q }: { q: Quote }) {
  const loss = q.cost_per_piece - q.buyer_price_per_piece;
  return (
    <ul className="facts on-gold">
      <li><span>The buyer pays a piece</span><span>{inr(q.buyer_price_per_piece)}</span></li>
      <li><span>Cost a piece: material {inr(q.material_per_piece)}, labour {inr(q.labour_per_piece)}, other {inr(q.overhead_per_piece)}</span><span>{inr(q.cost_per_piece)}</span></li>
      <li><span>Cost plus margin</span><span>{inr(q.floor_price_per_piece)}</span></li>
      <li><span>{q.below_cost ? "Loss on every piece: renegotiate before splitting" : q.below_floor ? `Short of the margin a piece, ${inr(q.gap_total)} on the order` : "The price covers cost and margin"}</span>
        <span>{q.below_cost ? inr(loss) : q.below_floor ? inr(q.gap_per_piece) : "Covered"}</span></li>
    </ul>
  );
}

function Planning({ v, a, ro }: { v: FederationView; a: Actions; ro: boolean }) {
  const ui = useUi(), s = v.stage!.stage, o = v.order;
  if (s === "cost") return (
    <section className={`now ${ro ? "theirs" : "yours"}`} aria-labelledby="now-h">
      <p className="kick">{ro ? "Being planned" : "Waiting on you"}</p>
      <h2 id="now-h">Work out what a piece costs the groups</h2>
      <p className="why">Before taking the order: material, a fair day's wage spread over what members really make in a day, and the order's other costs.</p>
      {!ro && (
        <form className="inline-form" onSubmit={(e) => {
          e.preventDefault();
          const x = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
          ui.act(() => post(`/orders/${o.id}/quote`, { daily_wage: toPaise(x.wage), margin_bp: Math.round(+x.margin * 100) }), "Costed");
        }}>
          <Field label="A day's wage (₹)"><input name="wage" {...RUPEES} defaultValue="400" /></Field>
          <Field label="Margin (%)"><input name="margin" type="number" min={0} max={100} required defaultValue={10} /></Field>
          <button className="btn">Work out the cost</button>
        </form>
      )}
    </section>
  );
  if (s === "split") return (
    <section className={`now ${ro ? "theirs" : "yours"}`} aria-labelledby="now-h">
      <p className="kick">{ro ? "Being planned" : "Waiting on you"}</p>
      <h2 id="now-h">Split the order across the groups</h2>
      <p className="why">Costed at a day's wage of {inr(v.quote?.daily_wage ?? 0)}. If the price covers the cost, split the order by what each group can make.</p>
      {v.quote && <QuoteList q={v.quote} />}
      {!ro && <div className="btns"><button className="btn" onClick={a.split}>Split across groups</button><button className="btn ghost" onClick={a.recost}>Cost again</button></div>}
    </section>
  );
  return (
    <>
      <section className={`now ${ro ? "theirs" : "yours"}`} aria-labelledby="now-h">
        <p className="kick">{ro ? "Being planned" : "Waiting on you"}</p>
        <h2 id="now-h">Check the split, then approve it</h2>
        <p className="why">Paaludar split the order by what each group can make in {v.split?.days} working days{v.split?.reserve ? ", keeping a reserve for groups that fall behind" : ""}. Each leader then splits her group's share.</p>
        {!ro && <div className="btns"><button className="btn" onClick={a.approve}>Approve split</button><button className="btn ghost" onClick={a.split}>Split again</button></div>}
      </section>
      <section aria-labelledby="split-h">
        <h2 id="split-h" className="section-h">Proposed split</h2>
        <p className="soft" style={{ margin: "4px 0 12px" }}>What each group can make by the due date, from its members' measured rates. New groups get a smaller, safer share.</p>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Group</th><th className="r">Can make</th><th className="r">Share</th></tr></thead>
            <tbody>{v.groups.map((g) => (
              <tr key={g.id}><td><b>{g.name}</b><br /><span className="soft">{g.village}</span></td><td className="r">{n(g.capacity)}</td><td className="r"><b>{n(g.share)}</b></td></tr>
            ))}</tbody>
          </table>
        </div>
        {v.split && <p style={{ marginTop: 12 }}>Kept back in reserve: {n(v.split.reserve)} pieces.{v.split.unplaced > 0 && <span className="bad"> {n(v.split.unplaced)} pieces could not be placed: the groups can't make the whole order in time.</span>}</p>}
        {v.split?.notes.map((x) => <p key={x} className="soft">{x}</p>)}
        {!!v.split?.left_out.length && o.trade_label && <p className="soft">Only groups with active members in {o.trade_label.toLowerCase()} are in the split.</p>}
      </section>
    </>
  );
}

function GroupDrawer({ g, a, ro, close }: { g: FedGroup; a: Actions; ro: boolean; close: () => void }) {
  const ui = useUi();
  const p = g.payout, adv = g.advance.advance, d = g.delivery, short = p?.short_inr && p.short_inr !== "0";
  const acts: [string, () => void, boolean?][] = [];
  if (!ro) {
    if (g.stage.stage === "nobody") acts.push(["Take the pieces back", () => a.giveback(g), true]);
    if (g.stage.stage === "receipt") acts.push(["Record the buyer's receipt", () => a.receipt(g), true]);
    if (g.stage.stage === "inspect") acts.push(["Record the check on its pieces", () => a.mat.inspect(g), true]);
    if (g.stage.stage === "close") acts.push(["Close the delivery", () => a.closedel(g), true]);
    if (g.stage.stage === "release" && !short) acts.push(["Release the pay", () => a.release(g), true]);
    if (g.stage.stage === "release" && short) acts.push(["Record the buyer's payment", a.pay, true]);
    if (p?.to_pay.length) acts.push(["Open the payments", () => a.byhand(g), true]);
    for (const f of p?.failed ?? []) acts.push([`Try paying ${f.name || f.member} again`, () => a.retry(f.line, f.name || f.member)], [`Correct ${f.name || f.member}'s account`, () => a.account(f.member, f.name || f.member)]);
    if (p?.fund_payment?.status === "failed") acts.push(["Try the group fund again", () => a.fund(g)]);
    if (g.advance.can_offer) acts.push([`Offer an advance for material, up to ${rs(g.advance.cap_inr)}`, () => a.advance(g)]);
    if (adv?.paid === "failed") acts.push(["Try the advance again", () => a.advretry(g)]);
    if (d && !(p && (p.paid_members || p.failed.length || p.status === "paid"))) acts.push(["Record a buyer deduction", () => a.deduct(g)]);
    for (const x of sharedSets(g).filter((x) => !x.shared_allowed)) acts.push([`Check the account ${names([x.name, ...x.shared_with])} share`, () => a.allow(x)]);
  }
  const sets = sharedSets(g);
  return (
    <Drawer title={g.name} sub={`${g.village}. Share ${plural(g.share, "piece")}.`} onClose={close}>
      <p className={g.stage.who === "federation" ? "bad" : "soft"}>{groupLine(g)}</p>
      {acts.length > 0 && (
        <div className="stack">{acts.map(([label, fn, main]) => <button key={label} className={`btn${main ? " ink" : ""}`} onClick={fn}>{label}</button>)}</div>
      )}
      {g.committed > 0 && <><h3>Making</h3><Facts rows={[
        ["Made", `${n(g.made)} of ${n(g.committed)}`], ["Should be at by now", n(g.expected)],
        ["Behind", g.short ? <span className="bad">{n(g.short)} at today's pace</span> : null],
        ["Behind on her own number", g.behind.length ? names(g.behind) : null],
        ["Handed in", g.handed_in ? `${n(g.handed_in)}, ${n(g.passed)} passed` : null]]} /></>}
      {g.dispatch?.last && <><h3>Check before sending</h3><Facts rows={[["Looked at", n(g.dispatch.last.looked_at)], ["Faulty", n(g.dispatch.last.faulty)], ["Result", g.dispatch.last.ok ? "Good to send" : "Sent back"],
        ["What was wrong", g.dispatch.last.note], ["Whose", g.dispatch.last.whose.length ? names(g.dispatch.last.whose.map((x) => `${x.name} (${x.pieces})`)) : null]]} /></>}
      {d && <><h3>Delivery</h3><Facts rows={[["Sent", n(d.sent)], ["Accepted", n(d.accepted)], ["Closed", d.closed ? "Yes" : "Not yet"],
        ["Held back by the buyer", g.deducted_inr !== "0" ? rs(g.deducted_inr) : null]]} /></>}
      {p && <><h3>Pay</h3><Facts rows={[
        ["Now", ({ draft: "Shares ready", voting: "Members voting", approved: "Approved", paid: "Paid" } as Record<string, string>)[p.status] ?? p.status],
        ["For accepted pieces", rs(p.received_inr)], ["To the group fund", rs(p.group_fund_inr)], ["Shared by members", rs(p.labour_pool_inr)],
        ["Vote", `${p.vote.approvals} of ${p.vote.eligible} approved`], ["Paid", p.paid_members ? `${p.paid_members} of ${p.members} members` : null],
        ["Buyer's money", short && p.status !== "paid" ? <span className="bad">{rs(p.short_inr)} short for this group</span> : null],
        ...p.failed.map((f) => [f.name || f.member, <span className="bad">{f.reason}</span>] as [string, ReactNode]),
        ["Group fund payment", p.fund_payment?.status === "failed" ? <span className="bad">{p.fund_payment.reason}</span> : null]]} /></>}
      {!!p?.paid_by_hand.length && <><h3>Paid by the federation</h3><ul className="rows">{p.paid_by_hand.map((x) => (
        <li key={x.id}><span><b>{x.name ?? "Group fund"}</b>, {rs(x.amount_inr)}<span className="soft pay-to">{x.method === "cash" ? "Cash, confirmed with her PIN" : `${x.to}, reference ${x.ref}`}</span></span>
          {!ro && x.method !== "cash" && <button className="btn small" onClick={() => cameBack(ui, x)} aria-label={`${x.name ?? "Group fund"}: it came back`}>It came back</button>}</li>))}</ul></>}
      {adv && <><h3>Advance</h3><p>{rs(adv.amount_inr)}: {adv.status === "offered" ? "waiting for the leader" : adv.status === "declined" ? "declined"
        : adv.paid === "processed" ? `paid to ${adv.to}` : adv.paid === "failed" ? `not paid, ${adv.reason}` : "being paid"}
        {adv.repaid_inr != null ? `; ${rs(adv.repaid_inr)} repaid from material, ${rs(adv.outstanding_inr)} outstanding` : ""}.</p></>}
      {sets.length > 0 && <><h3>Shared accounts</h3>{sets.map((x) => (
        <p key={x.member}>One account for {names([x.name, ...x.shared_with])}{x.shared_allowed ? ", cleared." : <>. <Chip tone="bad">Payments held</Chip></>}</p>
      ))}</>}
    </Drawer>
  );
}

function BuyerUpdate({ orderId, day }: { orderId: number; day: string }) {
  const ui = useUi();
  const [lang, setLang] = useState("en");
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<{ message: string; notes: string[] } | null>(null);
  const write = async () => {
    setBusy(true);
    try { setOut(await post(`/orders/${orderId}/buyer-update`, { day, language: lang })); }
    catch (e) { ui.toast((e as Error).message, true); }
    finally { setBusy(false); }
  };
  return (
    <div className="dlg-form">
      <Field label="Language"><select value={lang} onChange={(e) => setLang(e.target.value)}><option value="en">English</option><option value="hi">Hindi</option></select></Field>
      <div><button className="btn ink" type="button" onClick={write} disabled={busy}>{busy ? "Writing" : "Write update"}</button></div>
      {out && <>
        <Field label="Message"><textarea id="up-text" rows={7} defaultValue={out.message} /></Field>
        {out.notes.map((x) => <p key={x} className="soft">{x}</p>)}
        <div><button className="btn" type="button" onClick={() => navigator.clipboard.writeText((document.getElementById("up-text") as HTMLTextAreaElement).value)
          .then(() => ui.toast("Copied"), () => ui.toast("Couldn't copy: select the text and copy it", true))}>Copy message</button></div>
      </>}
    </div>
  );
}

interface LinkRow { id: number; created_at: string; expires_at: string; last_seen_at: string | null; revoked_at: string | null; active: boolean }

function TrackingLinks({ orderId }: { orderId: number }) {
  const ui = useUi();
  const [rows, setRows] = useState<LinkRow[] | null>(null);
  const [made, setMade] = useState<{ url: string; expires: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  const list = () => setVersion((x) => x + 1);
  useEffect(() => {
    let live = true;
    api<LinkRow[]>(`/orders/${orderId}/buyer-links`).then((r) => live && setRows(r), (e: Error) => live && ui.toast(e.message, true));
    return () => { live = false; };
  }, [orderId, version, ui]);
  const create = async () => {
    setBusy(true);
    try {
      const r = await post<{ path: string; expires_at: string }>(`/orders/${orderId}/buyer-links`);
      setMade({ url: location.origin + r.path, expires: r.expires_at });
      list();
    } catch (e) { ui.toast((e as Error).message, true); }
    finally { setBusy(false); }
  };
  const off = (id: number) => post(`/orders/${orderId}/buyer-links/${id}/revoke`).then(() => { ui.toast("Link switched off"); list(); }, (e: Error) => ui.toast(e.message, true));
  return (
    <div className="dlg-form">
      {made && <>
        <Field label="Send this link to the buyer. It is shown only now, so copy it before you close this."><input id="bl-url" readOnly value={made.url} /></Field>
        <div><button className="btn" type="button" onClick={() => navigator.clipboard.writeText(made.url).then(() => ui.toast("Copied"),
          () => { (document.getElementById("bl-url") as HTMLInputElement).select(); ui.toast("Select the link and copy it", true); })}>Copy link</button></div>
        <p className="soft">It works until {shortDate(made.expires)}. Anyone with the link sees this order's page, so send it only to the buyer.</p>
      </>}
      <div><button className="btn ink" type="button" onClick={create} disabled={busy}>Create a link</button></div>
      <h3>Links for this order</h3>
      {rows === null ? <p className="soft">Loading</p> : rows.length === 0 ? <p className="soft">No links yet.</p> : (
        <ul className="rows">{rows.map((x) => (
          <li key={x.id}>
            <span><b>{x.active ? "Active" : x.revoked_at ? "Switched off" : "Expired"}</b>. Created {shortDate(x.created_at)}{x.active ? `, works until ${shortDate(x.expires_at)}` : ""}.
              {" "}{x.last_seen_at ? `The buyer last opened it on ${shortDate(x.last_seen_at)}.` : "Not opened yet."}</span>
            {x.active && <button className="btn small" type="button" onClick={() => off(x.id)}>Switch off</button>}
          </li>
        ))}</ul>
      )}
    </div>
  );
}

const CALL_LABEL: Record<string, string> = { pending: "waiting", placed: "in progress", answered: "answered", missed: "missed", skipped: "not needed", placing: "being placed" };

function Calls({ v }: { v: FederationView }) {
  const c = Object.entries(v.calls_tonight);
  return (
    <div className="dlg-form">
      {c.length ? <ul className="plain-list">{c.map(([k, x]) => <li key={k}>{x} {CALL_LABEL[k] || k}</li>)}</ul> : <p className="soft">No calls scheduled.</p>}
      {v.unreached.length > 0 && <p className="bad">Not reached: {names(v.unreached.map((u) => u.member))}. Their leaders can enter the counts.</p>}
      {v.leaders_unreached.length > 0 && <p className="bad">Leaders not reached with the morning news: {names(v.leaders_unreached.map((u) => u.member))}. It is on their screens.</p>}
    </div>
  );
}
