// What is waiting on whom, from the view payloads. The rules follow the current dashboard's
// queue(), cardText() and leaderNow() in web/dashboard.html, written as plain sentences.

import { n, names, plural, rs } from "./format";
import type { FedGroup, FederationView, LeaderView } from "./types";

export interface Job {
  what: string;
  why: string;
  label: string; // the button, named for what it does
}

/** The office bearer's jobs, most pressing first. */
export function federationJobs(v: FederationView): Job[] {
  const o = v.order, jobs: Job[] = [];
  if (v.stage?.stage === "cost") jobs.push({ what: "Work out what a piece costs the groups", why: "Material, a fair day's wage over what members really make in a day, and the order's other costs.", label: "Work out the cost" });
  if (v.stage?.stage === "split") jobs.push({ what: "Split the order across the groups", why: "Each group gets a share by what it can make before the due date.", label: "Split across groups" });
  if (v.stage?.stage === "approve") jobs.push({ what: "Check and approve the split", why: "Each leader then splits her group's share among its members.", label: "Approve split" });
  for (const g of v.groups) {
    const s = g.stage.stage, p = g.payout;
    if (s === "receipt") jobs.push({ what: `Record the buyer's receipt for ${g.name}`, why: `${n(g.passed)} pieces passed the group's own check.`, label: "Record receipt" });
    if (s === "close" && g.delivery) jobs.push({ what: `Close ${g.name}'s delivery`, why: `The buyer accepted ${n(g.delivery.accepted)} of ${n(g.delivery.sent)}. Closing locks the numbers.`, label: "Close delivery" });
    if (s === "release" && p) {
      if (p.short_inr && p.short_inr !== "0") jobs.push({ what: `Record the buyer's payment to release ${g.name}'s pay`, why: `The buyer's money is ${rs(p.short_inr)} short for this group.`, label: "Record payment" });
      else jobs.push({ what: `Release ${g.name}'s pay`, why: `Members approved, ${p.vote.approvals} of ${p.vote.eligible}. Each share goes to her own account, the fund to the group's.`, label: "Release pay" });
    }
    for (const f of p?.failed ?? []) jobs.push({ what: `The payment to ${f.name || f.member} failed (${g.name})`, why: f.reason, label: "Try again" });
    if (p?.fund_payment?.status === "failed") jobs.push({ what: `${g.name}'s group fund was not paid`, why: p.fund_payment.reason ?? "", label: "Try again" });
    if (g.advance.advance?.paid === "failed") jobs.push({ what: `${g.name}'s advance was not paid`, why: g.advance.advance.reason ?? "", label: "Try again" });
  }
  if (o.started_on && !o.has_sample) jobs.push({ what: "Upload a photo of the buyer's sample", why: "Leaders check every piece against it.", label: "Upload sample" });
  if (v.fulfilment.uncovered > 0 && o.started_on) jobs.push({ what: `${plural(v.fulfilment.uncovered, "piece")} still need a group`, why: v.reserve_plan.pending ? `Members are considering offers for ${n(v.reserve_plan.pending)} of them.` : "Offer them to members who are ahead of their numbers.", label: "Make offers" });
  return jobs;
}

/** One sentence on where a group stands. */
export function groupLine(g: FedGroup): string {
  const s = g.stage, p = g.payout;
  switch (s.stage) {
    case "share": return `The leader is splitting its ${n(g.share)} pieces among members.`;
    case "asking": return `Members are answering their calls: ${s.answered} of ${s.asked} so far.`;
    case "making": return g.committed ? `Made ${n(g.made)} of ${n(g.committed)}${g.short ? `, ${n(g.short)} behind` : ""}.` : `Making ${n(g.share)} pieces.`;
    case "receipt": return `Everyone has handed in. Waiting for your record of the buyer's receipt.`;
    case "close": return g.delivery ? `The buyer accepted ${n(g.delivery.accepted)} of ${n(g.delivery.sent)}. Waiting for you to close the delivery.` : "Waiting for you to close the delivery.";
    case "prepare": return "The leader is working out each member's pay.";
    case "open_vote": return "The leader is about to start the pay vote.";
    case "voting": return p ? `Voting on pay: ${p.vote.approvals} of ${p.vote.eligible} approved, ${Math.floor(p.vote.eligible / 2) + 1} needed.` : "Voting on pay.";
    case "release": return "Members approved the pay. Waiting for you to release it.";
    case "paying": return "Pay released. Some payments still need a retry.";
    case "paid": return "Every member has been paid.";
    default: return "Waiting for the split.";
  }
}

export interface LeaderNow {
  yours: boolean;
  title: string;
  why: string;
  label?: string;
}

export function leaderNow(v: LeaderView): LeaderNow {
  const st = v.stage, g = v.group, p = v.payout;
  switch (st.stage) {
    case "cost": case "split": case "approve":
      return { yours: false, title: "The federation is planning the order.", why: "Your group's share shows here once the split is approved." };
    case "share":
      return { yours: true, title: `Split your group's ${n(g.share)} pieces among members.`, why: "Paaludar suggests numbers from what each one really makes, with a little extra to cover rejects.", label: "Split among members" };
    case "asking":
      return { yours: false, title: "Members are hearing their numbers on their calls.", why: `${st.answered} of ${st.asked} have answered. Anyone who says fewer has the rest offered to others.` };
    case "making":
      return { yours: true, title: "When a member brings her pieces, count and check them.", why: st.handovers_missing?.length ? `Still to hand in: ${names(st.handovers_missing)}.` : "Members report what they made on their evening calls.", label: "Record a handover" };
    case "receipt":
      return { yours: false, title: "Everyone has handed in.", why: "The federation sends the pieces and records what the buyer accepted." };
    case "close":
      return { yours: false, title: "The buyer's receipt is in.", why: "The federation closes the delivery, which locks the numbers." };
    case "prepare":
      return { yours: true, title: "Work out each member's pay.", why: v.delivery ? `The buyer accepted ${n(v.delivery.accepted)} of ${n(v.delivery.sent)}. Material and costs come off first, then the group fund; the rest is shared by pieces paid for.` : "", label: "Prepare payout" };
    case "open_vote":
      return { yours: true, title: "Check each member's pay, then start the vote.", why: "Starting the vote freezes the numbers, and each member hears her own on a call.", label: "Start the vote" };
    case "voting": {
      const need = p ? Math.floor(p.vote.eligible / 2) + 1 : 0;
      const left = p ? need - p.vote.approvals : 0;
      const waiting = p?.statements.filter((x) => !x.vote).map((x) => x.name) ?? [];
      return { yours: false, title: left === 1 ? "One more yes and your group's pay goes out." : left > 1 ? `${left} more yes votes and your group's pay goes out.` : "The vote has passed.", why: waiting.length ? `Waiting for ${names(waiting)}. Each hears her pay after her PIN and votes on her call.` : "" };
    }
    case "release":
      return { yours: false, title: "Your members approved the pay.", why: "The federation releases it once the buyer's payment covers it." };
    case "paying":
      return { yours: false, title: "The pay has been released.", why: "Payments are going through. The federation retries any that fail." };
    default:
      return { yours: false, title: "Every member has been paid.", why: "Their records are updated for the next order." };
  }
}
