// What is waiting on whom, from the view payloads, as plain sentences.

import { inr, n, names, plural, roundName, rs, byCall } from "./format";
import type { BuyerReport, FedGroup, FederationView, LeaderView, SharedAccount } from "./types";

export type JobAct = "sample" | "receipt" | "closedel" | "pay" | "release" | "byhand" | "retry" | "fund" | "advretry" | "allow" | "offers" | "account" | "nextround" | "refund" | "giveback" | "matlist" | "matbuy" | "matsend" | "inspect" | "report";

export interface Job {
  act: JobAct;
  what: string;
  why: string;
  label: string; // the button, named for what it does
  group?: FedGroup;
  line?: number;
  name?: string;
  member?: string;
  account?: SharedAccount;
  report?: BuyerReport;
  second?: { act: JobAct; label: string };
}

/** One entry per set of members who share an account. */
export function sharedSets(g: FedGroup) {
  const seen = new Set<string>();
  return g.shared_accounts.filter((x) => {
    if (seen.has(x.name)) return false;
    [x.name, ...x.shared_with].forEach((k) => seen.add(k));
    return true;
  });
}

/** The office bearer's jobs once the order is in production, most pressing first. */
export function federationJobs(v: FederationView): Job[] {
  const o = v.order, jobs: Job[] = [];
  const m = v.material;
  for (const r of v.reports.filter((x) => !x.answer)) jobs.push({ act: "report", report: r, what: `The buyer reports a problem with ${plural(r.pieces, "piece")}`, why: r.reason, label: "Read and answer" });
  if (m?.list_it) jobs.push({ act: "matlist", what: "List the material for one piece", why: "You buy it for every group, so that all of them work from the same material. Nobody can start without it.", label: "Add a material" });
  if (m?.buy) jobs.push({ act: "matbuy", what: `Buy the ${names(m.items.filter((x) => x.short).map((x) => x.name.toLowerCase()))}`,
    why: `Still to buy: ${names(m.items.filter((x) => x.short).map((x) => `${plural(x.to_buy, x.unit)} of ${x.name.toLowerCase()}`))}. Check it against the approved sample when it comes.`, label: "Record a purchase" });
  for (const gid of m?.send ?? []) {
    const g = v.groups.find((x) => x.id === gid), trouble = m!.items.flatMap((x) => x.groups).find((x) => x.id === gid && x.short && x.problem)?.problem;
    if (g) jobs.push({ act: "matsend", group: g, what: `Send ${g.name} its material`, why: trouble ? `The leader wrote: ${trouble}` : "Its leader counts it, and then her members can be asked.", label: "Record what you send" });
  }
  for (const g of v.groups) {
    const s = g.stage.stage, p = g.payout;
    if (s === "inspect" && g.dispatch) jobs.push({ act: "inspect", group: g, what: `Check ${g.name}'s pieces before they are sent`,
      why: `${g.dispatch.last && !g.dispatch.last.ok ? "They went back once and have been gone through again. " : ""}Look at ${n(g.dispatch.look_at)} of ${n(g.dispatch.lot)}.`, label: "Record the check" });
    if (s === "receipt") jobs.push({ act: "receipt", group: g, what: `Record the buyer's receipt for ${g.name}`, why: `${n(g.passed)} pieces passed the group's own check.`, label: "Record receipt" });
    if (s === "close" && g.delivery) jobs.push({ act: "closedel", group: g, what: `Close ${g.name}'s delivery`, why: `The buyer accepted ${n(g.delivery.accepted)} of ${n(g.delivery.sent)}. Closing locks the numbers.`, label: "Close delivery" });
    if (s === "release" && p) {
      if (p.short_inr && p.short_inr !== "0") jobs.push({ act: "pay", group: g, what: `Record the buyer's payment to release ${g.name}'s pay`, why: `The buyer's money is ${rs(p.short_inr)} short for this group.`, label: "Record payment" });
      else jobs.push({ act: "release", group: g, what: `Release ${g.name}'s pay`, why: `Members approved, ${p.vote.approvals} of ${p.vote.eligible}. Each share goes to her own account, the fund to the group's.`, label: "Release pay" });
    }
    if (p?.to_pay.length) jobs.push({ act: "byhand", group: g, what: `Pay ${g.name}`, why: `${plural(p.to_pay.length, "payment")} to make from the federation's bank or UPI app, then record here.`, label: "Open the payments" });
    for (const f of p?.failed ?? []) jobs.push({ act: "retry", group: g, line: f.line, name: f.name || f.member, what: `The payment to ${f.name || f.member} failed (${g.name})`, member: f.member,
      why: f.proposed ? `${f.reason}. Her new account ${f.proposed} waits for her yes, with her PIN; try again after that.` : f.reason, label: "Try again", second: { act: "account", label: "Correct her account" } });
    if (s === "nobody") jobs.push({ act: "giveback", group: g, what: `Nobody in ${g.name} could take the work`, why: `Take back its ${n(g.share)} pieces. They go to the reserve, for groups that are ahead.`, label: "Take the pieces back" });
    if (p?.fund_payment?.status === "failed") jobs.push({ act: "fund", group: g, what: `${g.name}'s group fund was not paid`, why: p.fund_payment.reason ?? "", label: "Try again" });
    if (g.advance.advance?.paid === "failed") jobs.push({ act: "advretry", group: g, what: `${g.name}'s advance was not paid`, why: g.advance.advance.reason ?? "", label: "Try again" });
    for (const x of sharedSets(g).filter((x) => !x.shared_allowed))
      jobs.push({ act: "allow", group: g, account: x, what: `One account for ${names([x.name, ...x.shared_with])} (${g.name})`, why: "Payments to it are held until you check it.", label: "Check and clear" });
  }
  if (v.reserve_plan.offers.length) {
    const total = v.reserve_plan.offers.reduce((a, x) => a + x.reserve_pieces, 0);
    jobs.push({ act: "offers", what: `Offer ${plural(total, "piece")} from the reserve`, why: "Members ahead of schedule have room for more work.", label: "Review offers" });
  }
  if (v.family.can_open && v.family.missing > 0) jobs.push({ act: "nextround", what: `The buyer is still missing ${plural(v.family.missing, "piece")}`,
    why: "Agree a new date with the buyer, then open another round to make them. If the buyer doesn't want them, end the order under Order tools.", label: `Open a ${roundName(v.family.round + 1)}` });
  if (v.family.money.owed_back > 0) jobs.push({ act: "refund", what: `Pay ${inr(v.family.money.owed_back)} back to the buyer`, why: "Pay it from the federation's bank account, then record it here.", label: "Record the refund" });
  if (o.started_on && !o.has_sample && !o.cancelled) jobs.push({ act: "sample", what: "Upload a photo of the buyer's sample", why: "Leaders check every piece against it.", label: "Upload sample" });
  return jobs;
}

/** One sentence on where a group stands. */
export function groupLine(g: FedGroup): string {
  const s = g.stage, p = g.payout;
  switch (s.stage) {
    case "brief": return s.who === "leader" ? "The leader is checking her copy of the sample and the order sheet." : "Work waits for the buyer's sample.";
    case "share": return `The leader is splitting its ${n(g.share)} pieces among members.`;
    case "asking": return byCall(`Members are answering their calls: ${s.answered} of ${s.asked} so far.`, `The leader is asking each member: ${s.answered} of ${s.asked} have answered.`);
    case "material": return s.who === "leader" ? "The material is on its way. The leader counts it when it arrives." : "The group can't start until it has its material.";
    case "inspect": return "Everyone has handed in. Check some of the pieces before they are sent.";
    case "fixing": return `Too many faults${g.dispatch?.last?.note ? ` (${g.dispatch.last.note.replace(/[.\s]+$/, "")})` : ""}: the leader is going through the pieces again.`;
    case "making": return g.committed ? `Made ${n(g.made)} of ${n(g.committed)}${g.short ? `, ${n(g.short)} behind at today's pace` : ""}.` : `Making ${n(g.share)} pieces.`;
    case "receipt": return "The pieces are ready to go. Waiting for your record of the buyer's receipt.";
    case "close": return g.delivery ? `The buyer accepted ${n(g.delivery.accepted)} of ${n(g.delivery.sent)}. Waiting for you to close the delivery.` : "Waiting for you to close the delivery.";
    case "prepare": return "The leader is working out each member's pay.";
    case "open_vote": return "The leader is about to start the pay vote.";
    case "voting": return p ? `Voting on pay: ${p.vote.approvals} of ${p.vote.eligible} approved, ${Math.floor(p.vote.eligible / 2) + 1} needed.` : "Voting on pay.";
    case "release": return "Members approved the pay. Waiting for you to release it.";
    case "paying": return p?.to_pay.length ? `Pay released: ${plural(p.to_pay.length, "payment")} still to make.` : "Pay released. Some payments need another try.";
    case "paid": return "Every member has been paid.";
    case "nobody": return "Every member said no, so nobody is making this share.";
    case "loss": return `The buyer's money for this group is ${rs(s.lost_inr)} short of its material and other costs, so there is no pay to share. Settle this with the group in person.`;
    case "stopped": return "Stopped: the order was cancelled before anyone here had finished a piece.";
    default: return "Waiting for the split.";
  }
}

export interface GroupProgress { part: number; whole: number; mark?: number; text: string; status: string; tone?: "good" | "bad" | "yours" }

/** What a group's row shows: how far it is in the step it is on, and one short status. */
export function groupProgress(g: FedGroup): GroupProgress {
  const s = g.stage, p = g.payout, d = g.delivery;
  const accepted = d ? { part: d.accepted, whole: d.sent, text: `${n(d.accepted)} of ${n(d.sent)} accepted` } : { part: 0, whole: g.share, text: plural(g.share, "piece") };
  const votes = p && { part: p.vote.approvals, whole: p.vote.eligible, mark: Math.floor(p.vote.eligible / 2) + 1, text: `${p.vote.approvals} of ${p.vote.eligible} approved the pay` };
  switch (s.stage) {
    case "brief": return { part: 0, whole: g.share, text: plural(g.share, "piece"), status: s.who === "leader" ? "Leader is checking the sample" : "Waiting for the sample" };
    case "share": return { part: 0, whole: g.share, text: plural(g.share, "piece"), status: "Leader is sharing it out" };
    case "asking": return { part: s.answered ?? 0, whole: s.asked ?? 0, text: `${s.answered} of ${s.asked} members answered`, status: "Members are answering" };
    case "material": return { part: 0, whole: g.share, text: plural(g.share, "piece"), status: s.who === "leader" ? "Material on its way" : "Needs its material", ...(s.who === "leader" ? {} : { tone: "yours" as const }) };
    case "inspect": return { part: g.passed, whole: g.share, text: `${n(g.passed)} passed the group's check`, status: "Check the pieces", tone: "yours" };
    case "fixing": return { part: g.passed, whole: g.share, text: `${n(g.passed)} good so far`, status: "Leader is fixing pieces", tone: "bad" };
    case "making": {
      const whole = g.committed || g.share;
      return { part: g.made, whole, mark: g.short > 0 ? g.expected : undefined, text: `${n(g.made)} of ${n(whole)} made`,
        ...(g.short > 0 ? { status: `${n(g.short)} behind`, tone: "bad" as const } : { status: g.made >= whole ? "All made" : "On track" }) };
    }
    case "nobody": return { part: 0, whole: g.share, text: "Every member said no", status: "Take the pieces back", tone: "yours" };
    case "loss": return { ...accepted, status: "Costs not covered", tone: "bad" };
    case "stopped": return { part: 0, whole: 0, text: "No pieces finished", status: "Stopped" };
    case "receipt": return { part: g.passed, whole: g.share, text: `${n(g.passed)} passed the group's check`, status: "Record the receipt", tone: "yours" };
    case "close": return { ...accepted, status: "Close the delivery", tone: "yours" };
    case "prepare": case "open_vote": return { ...accepted, status: "Leader is working out pay" };
    case "voting": return { ...(votes ?? accepted), status: "Voting on pay" };
    case "release": return { ...(votes ?? accepted), status: "Release the pay", tone: "yours" };
    case "paying": case "paid": {
      const text = p ? `${p.paid_members} of ${p.members} members paid` : "";
      return { part: p?.paid_members ?? 0, whole: p?.members ?? 0, text, ...(s.stage === "paid" ? { status: "Paid", tone: "good" as const } : { status: "Some payments to retry", tone: "bad" as const }) };
    }
    default: return { part: 0, whole: g.share, text: plural(g.share, "piece"), status: "Waiting for the split" };
  }
}

/** Groups that need someone first: the federation's turn, then the ones in trouble, then the rest as they were. */
export function groupsByNeed(groups: FedGroup[]) {
  const rank = (g: FedGroup) => { const t = groupProgress(g).tone; return t === "yours" ? 0 : t === "bad" ? 1 : t === "good" ? 3 : 2; };
  return [...groups].sort((a, b) => rank(a) - rank(b));
}

export type LeaderAct = "share" | "adjust" | "handover" | "prepare" | "startvote" | "giveback" | "receive" | "look" | "fixed";

export interface LeaderNow {
  yours: boolean;
  title: string;
  why: string;
  act?: LeaderAct;
  label?: string;
  second?: { act: LeaderAct; label: string };
}

export function leaderNow(v: LeaderView): LeaderNow {
  const st = v.stage, g = v.group, p = v.payout;
  const proposed = v.members.filter((m) => m.assignment?.status === "proposed" && m.assignment.accepted == null);
  switch (st.stage) {
    case "cost": case "split": case "approve":
      return { yours: false, title: "The federation is planning the order.", why: "Your group's share shows here once the split is approved." };
    case "brief":
      return st.who === "leader"
        ? { yours: true, title: "Check the sample and the order sheet with your members.", why: "Below: say when the sample arrives, ask about anything unclear, then confirm. You can split the work after that." }
        : { yours: false, title: "The buyer is settling the sample.", why: "Your group gets its own copy once the buyer approves it. Work starts after that." };
    case "material":
      return st.who === "leader"
        ? { yours: true, title: "Your group's material is on its way.", why: "When it arrives, count it and hold it against the sample. You can split the work once there is enough good material.", act: "receive", label: "It has arrived" }
        : { yours: false, title: "The federation is getting your group's material.", why: "It buys the same material for every group. You count it when it arrives, and work starts after that." };
    case "inspect":
      return { yours: false, title: "The federation looks at some of your pieces.", why: "It checks a few from each group before they go to the buyer. Label each member's bundle, so that a fault can be traced." };
    case "fixing": {
      const d = v.dispatch?.last;
      return { yours: true, title: "The federation sent your group's pieces back.", why: `It looked at ${n(d?.looked_at)} and ${n(d?.faulty)} had faults: ${(d?.note ?? "").replace(/[.\s]+$/, "")}. ${d?.whose.length ? `They are ${names(d.whose.map((x) => `${x.name}'s (${x.pieces})`))}. ` : ""}Go through all the pieces, mend what you can, then open each member's name and count her pieces again.`,
        act: "fixed", label: "We have gone through them all" };
    }
    case "share":
      return { yours: true, title: `Split your group's ${n(g.share)} pieces among members.`, why: "Paaludar suggests numbers from what each one really makes, with a little extra to cover rejects.", act: "share", label: "Split among members" };
    case "asking":
      return { yours: false, title: byCall("Members are hearing their numbers on their calls.", "Ask each member if her number is right."), why: byCall("", "Open her name and record what she says. ") + `${st.answered} of ${st.asked} have answered. Anyone who says fewer has the rest offered to others. If someone can't be reached, open her name: you can record her answer or free her pieces.`,
        ...(proposed.length > 1 ? { second: { act: "adjust" as const, label: "Change numbers before they are asked" } } : {}) };
    case "nobody":
      return { yours: true, title: "Nobody in your group could take the work.", why: "Give the pieces back, so that the federation can ask other groups.", act: "giveback", label: "Give the pieces back" };
    case "returned":
      return { yours: false, title: "Your group is not in this order.", why: "Nobody could take the work, and the pieces went back to the federation." };
    case "loss":
      return { yours: false, title: "There is no pay to share for this order.", why: `The buyer accepted too few pieces: their money is ${rs(st.lost_inr)} short of the material and other costs. Talk to the federation about how to settle it.` };
    case "stopped":
      return { yours: false, title: "The order was cancelled.", why: "Nobody in your group had finished a piece, so there is nothing more to do." };
    case "making":
      if (v.order.cancelled) return { yours: true, title: "The order was cancelled. Collect the finished pieces.", why: `Nobody needs to make more. Count and check what is finished; it is delivered and paid for as usual. ${st.handovers_missing?.length ? `Still to hand in: ${names(st.handovers_missing)}.` : ""}`, act: "handover", label: "Record a handover" };
      {
        const wait = v.members.filter((m) => m.pieces && !m.handed_in && (m.pieces.first === null || m.pieces.first === "rework"));
        if (wait.length) return { yours: true, title: "Check each member's first piece before she makes more.", why: `Still to check: ${names(wait.map((m) => m.name))}. She can hand in once it matches the sample.`, act: "look", label: "Record a first piece", second: { act: "handover", label: "Record a handover" } };
      }
      return { yours: true, title: "When a member brings her pieces, count and check them.", why: st.handovers_missing?.length ? `Still to hand in: ${names(st.handovers_missing)}.` : byCall("Members report what they made on their evening calls.", "Open a member's name to enter what she has made so far."), act: "handover", label: "Record a handover" };
    case "receipt":
      return { yours: false, title: "Everyone has handed in.", why: "The federation sends the pieces and records what the buyer accepted." };
    case "close":
      return { yours: false, title: "The buyer's receipt is in.", why: "The federation closes the delivery, which locks the numbers." };
    case "prepare":
      return { yours: true, title: "Work out each member's pay.", why: v.delivery ? `The buyer accepted ${n(v.delivery.accepted)} of ${n(v.delivery.sent)}. Material and costs come off first, then the group fund; the rest is shared by pieces paid for.` : "", act: "prepare", label: "Prepare payout" };
    case "open_vote":
      return { yours: true, title: "Check each member's pay, then start the vote.", why: byCall("Starting the vote freezes the numbers, and each member then hears her own, on a call or here with her PIN.", "Starting the vote freezes the numbers, and each member then sees her own here, with her PIN."), act: "startvote", label: "Start the vote" };
    case "voting": {
      const need = p ? Math.floor(p.vote.eligible / 2) + 1 : 0;
      const left = p ? need - p.vote.approvals : 0;
      const waiting = p?.statements.filter((x) => !x.vote).map((x) => x.name ?? x.member) ?? [];
      const disputed = p?.statements.filter((x) => x.vote === "dispute").map((x) => x.name ?? x.member) ?? [];
      if (disputed.length) return { yours: true, title: `${names(disputed)} said ${disputed.length === 1 ? "her" : "their"} pay is wrong.`, why: `Nothing is paid until this is settled. Go through the numbers together, then open ${disputed.length === 1 ? "her" : "each"} name and record how it was settled.` };
      return { yours: false, title: left === 1 ? "One more yes and your group's pay goes out." : left > 1 ? `${left} more yes votes and your group's pay goes out.` : "The vote has passed.",
        why: waiting.length ? `Waiting for ${names(waiting)}. ${byCall("Each hears her pay after her PIN and votes, on her call or here: open her name.", "Open her name and hand her the phone: she keys her PIN, sees her pay and votes.")}` : "" };
    }
    case "release":
      return { yours: false, title: "Your members approved the pay.", why: "The federation releases it once the buyer's payment covers it." };
    case "paying": {
      const failed = p?.statements.filter((x) => x.payment?.status === "failed").map((x) => x.name ?? x.member) ?? [];
      return { yours: false, title: "The pay has been released.", why: failed.length ? `Not paid yet: ${names(failed)}. Check her account with her; the federation tries again.` : p?.statements.some((x) => x.payment?.by_hand) ? "The federation is paying each member." : "Payments are going through." };
    }
    default:
      return { yours: false, title: "Every member has been paid.", why: "Their records are updated for the next order." };
  }
}

/** The most the buyer can still take from this group: the order, less what others delivered or still have to make. */
export function room(v: FederationView, g: FedGroup): number {
  return Math.max(0, v.order.quantity - v.groups.reduce((sum, x) => sum + (x.id === g.id ? 0 : x.delivery ? x.delivery.accepted : x.share), 0));
}
