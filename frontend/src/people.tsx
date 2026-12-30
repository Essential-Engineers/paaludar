// Groups and their members, dashboard accounts, the record check, and choosing a password.

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, post } from "./api";
import { useApp } from "./appContext";
import { herAccount } from "./face";
import { capital, LANG, n, plural, ROLE, byCall } from "./format";
import type { Account, Me, Trade } from "./types";
import { Chip, Field, useUi } from "./ui";

interface MemberRow {
  id: string; name: string; is_leader: boolean; language: string; phone: string; status: string; pin_locked: boolean;
  measured_rate: number | null; declared_rate: number; rate: number; paid_to: string | null; proposed: string | null; proposed_by_leader: boolean; trades: string[];
}
interface Members { group: { id: string; name: string; village: string; delivered_orders: number }; members: MemberRow[] }

function useTradeName() {
  const app = useApp();
  return (id: string) => app.trades.find((x) => x.id === id)?.label ?? id;
}

// Dialogs render outside the app context, so what they show is passed in.
function TradeChecks({ legend, trades }: { legend: string; trades: Trade[] }) {
  return (
    <fieldset className="ticks full">
      <legend>{legend}</legend>
      {trades.map((x) => <label key={x.id}><input type="checkbox" name="trades" value={x.id} /> {x.label}</label>)}
    </fieldset>
  );
}

const Consent = ({ who }: { who: string }) => (
  <label className="consent full">
    <input type="checkbox" name="consent" value="yes" required />
    <span>{who} heard the consent notice read out in her language: Paaludar keeps her name, phone number, LokOS ID, what she makes
      and where she is paid, to give her work and pay her. She can see it, have it put right, or stop at any time and have it removed. She is 18 or older, and she agreed.</span>
  </label>
);

function MemberFields({ trades, prefix = "" }: { trades: Trade[]; prefix?: string }) {
  return <>
    <Field label={`${prefix}LokOS member ID`}><input name="id" required maxLength={40} autoComplete="off" placeholder="from her LokOS record" /></Field>
    <Field label={prefix ? `${prefix}name` : "Name"}><input name="name" required maxLength={80} autoComplete="off" /></Field>
    <Field label="Phone she answers (a basic phone is enough)"><input name="phone" type="tel" inputMode="tel" required autoComplete="off" placeholder="98450 12345" /></Field>
    <Field label="Her language"><select name="language"><option value="kn">Kannada</option><option value="hi">Hindi</option></select></Field>
    <TradeChecks trades={trades} legend="What she can make (tick every one)" />
    <Field label="Pieces (or packs) a day she says she makes"><input name="declared_rate" type="number" min={1} max={500} required /></Field>
  </>;
}

const memberBody = (x: Record<string, string>, fd: FormData) => ({
  id: x.id.trim(), name: x.name.trim(), phone: x.phone.trim(), language: x.language,
  trades: fd.getAll("trades").map(String), declared_rate: +x.declared_rate, consent: x.consent === "yes",
});

export function GroupsPage() {
  const app = useApp(), ui = useUi(), tradeName = useTradeName();
  const leader = app.me.user.role === "leader";
  const [gid, setGid] = useState<string | null>(leader && app.me.groups.length === 1 ? app.me.groups[0].id : null);
  const ob = app.me.user.role === "office_bearer";

  const addGroup = () => ui.ask({
    title: "Add an SHG", wide: true,
    sub: "IDs come from LokOS, so no group or member is entered twice. The leader is the group's first member; she adds the rest from her own sign-in.",
    fields: <>
      <Field label="SHG's LokOS ID"><input name="gid" required maxLength={40} autoComplete="off" /></Field>
      <Field label="SHG's name"><input name="gname" required maxLength={80} autoComplete="off" /></Field>
      <Field label="Village"><input name="village" required maxLength={80} autoComplete="off" /></Field>
      <Field label="Pieces the leader can check and pack a day (optional)"><input name="checks" type="number" min={1} max={5000} /></Field>
      <Field label="Group's bank account, for its group fund (optional)"><input name="gbank" inputMode="numeric" autoComplete="off" /></Field>
      <Field label="Group's bank IFSC"><input name="gifsc" autoComplete="off" maxLength={11} /></Field>
      <h3 className="full">The leader</h3>
      <MemberFields trades={app.trades} prefix="Leader's " />
      <Field full label="Temporary password for her dashboard sign-in, 8 characters or more"><input name="password" minLength={8} required autoComplete="off" /></Field>
      <Consent who="The leader" />
    </>,
    submit: "Add SHG", done: "SHG added. Give the leader her phone number and temporary password to sign in.",
    onSubmit: async (x, fd) => {
      if (!fd.getAll("trades").length) throw new Error("Tick at least one thing the leader can make.");
      await post("/groups", { federation_id: app.me.user.federation?.id, id: x.gid.trim(), name: x.gname.trim(), village: x.village.trim(),
        checks_per_day: x.checks ? +x.checks : null, bank_account: x.gbank.trim() || null, ifsc: x.gifsc.trim() || null,
        leader: memberBody(x, fd), leader_password: x.password });
      await app.refresh();
      window.dispatchEvent(new Event("paaludar:accounts"));
    },
  });

  if (gid) return <MembersPage gid={gid} back={leader ? undefined : () => setGid(null)} />;
  return (
    <div className="page-col">
      <div className="page-head">
        <h1>Groups</h1>
        <p className="soft">The SHGs of {app.me.user.federation?.name ?? "your federation"} and what their members make. An order goes only to groups with active members in its trade.</p>
        {ob && <div className="btns"><button className="btn ink" onClick={addGroup}>Add an SHG</button></div>}
      </div>
      {app.groups.length === 0 ? <p className="soft">No groups yet.</p> : (
        <ul className="rows big-rows">{app.groups.map((g) => (
          <li key={g.id}>
            <span><b>{g.name}</b> <span className="soft">{g.village}. {plural(g.members, "member")}{g.pending ? `, ${g.pending} waiting for a PIN` : ""}.</span>
              <span className="chips">{g.trades.length ? g.trades.map((x) => <Chip key={x}>{tradeName(x)}</Chip>) : <Chip tone="bad">No active members yet</Chip>}</span></span>
            <button className="btn small" onClick={() => setGid(g.id)}>Members</button>
          </li>
        ))}</ul>
      )}
    </div>
  );
}

function MembersPage({ gid, back }: { gid: string; back?: () => void }) {
  const app = useApp(), ui = useUi(), tradeName = useTradeName();
  const [v, setV] = useState<Members | null>(null);
  const [version, setVersion] = useState(0);
  const again = useCallback(() => setVersion((x) => x + 1), []);
  useEffect(() => {
    let live = true;
    api<Members>(`/groups/${encodeURIComponent(gid)}/members`).then((r) => live && setV(r), (e: Error) => live && ui.toast(e.message, true));
    return () => { live = false; };
  }, [gid, version, ui]);
  if (!v) return <p className="empty soft">Loading</p>;
  const g = v.group, leads = app.me.user.role === "leader", myId = app.me.user.member_id, bearer = app.me.user.role === "office_bearer";
  const rate = (m: MemberRow) => m.measured_rate != null ? `${m.measured_rate} a day, measured` : `says ${m.declared_rate} a day (counted as ${m.rate} until measured)`;

  const addMember = () => ui.ask({
    title: `Add a member to ${g.name}`, wide: true, sub: "With her at the group meeting. She gets no work until she has set her PIN.",
    fields: <>
      <MemberFields trades={app.trades} />
      <Field label="Her UPI ID (optional)"><input name="upi_id" autoComplete="off" placeholder="name@bank" /></Field>
      <Field label="Or her bank account number (optional)"><input name="bank_account" inputMode="numeric" autoComplete="off" /></Field>
      <Field label="Bank IFSC, with the account"><input name="ifsc" autoComplete="off" maxLength={11} /></Field>
      <Consent who="She" />
    </>,
    submit: "Add member", done: "Member added. Set her PIN with her next.", after: again,
    onSubmit: async (x, fd) => {
      if (!fd.getAll("trades").length) throw new Error("Tick at least one thing she can make.");
      await post(`/groups/${encodeURIComponent(g.id)}/members`, { ...memberBody(x, fd),
        upi_id: x.upi_id.trim() || null, bank_account: x.bank_account.trim() || null, ifsc: x.ifsc.trim() || null });
    },
  });
  const pin = (m: MemberRow) => {
    const own = m.id === myId;
    ui.ask({
      title: own ? "Your PIN" : `${m.name}'s PIN`,
      sub: own ? "Four digits only you know. You key it before every statement and vote."
        : `Hand her the phone and let her key it herself: four digits only she knows. She keys it before every statement and vote.${m.status === "pending" ? "" : " The old PIN stops working. Whoever sets a PIN can't also change where she is paid."}`,
      fields: <Field label={own ? "Your PIN (4 digits)" : "Her PIN (4 digits)"}>
        <input name="pin" type="password" inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required autoComplete="new-password" title="Four digits, like 4821"
          onInput={(e) => { const i = e.currentTarget; i.value = i.value.replace(/[^0-9]/g, "").slice(0, 4); }} />
      </Field>,
      submit: "Set PIN", done: m.status !== "pending" ? "New PIN set" : own ? "You are active: you can now be given work" : `${m.name} is active: she can now be given work`, after: again,
      onSubmit: (x) => post(`/members/${encodeURIComponent(m.id)}/pin`, { pin: x.pin }),
    });
  };
  const account = (m: MemberRow) => ui.ask({
    title: m.id === myId ? "Where you are paid" : `Where ${m.name} is paid`,
    sub: m.id === myId ? `Now ${m.paid_to}. The change takes effect only after you say yes with your PIN, on the federation's phone.`
      : leads ? `Now ${m.paid_to}. The change takes effect only after she says yes with her PIN, on the federation's phone.`
      : `Now ${m.paid_to}. The change takes effect only after she says yes with her PIN, on her leader's phone.`,
    fields: <>
      <Field label="UPI ID"><input name="upi_id" autoComplete="off" placeholder="name@bank" /></Field>
      <Field label="Or bank account number"><input name="bank_account" inputMode="numeric" autoComplete="off" /></Field>
      <Field label="Bank IFSC, with the account"><input name="ifsc" autoComplete="off" maxLength={11} /></Field>
    </>,
    submit: "Save", done: "Saved; waiting for the yes, with the PIN", after: again,
    onSubmit: (x) => api(`/members/${encodeURIComponent(m.id)}/payout-account`, { method: "PUT",
      body: { upi_id: x.upi_id.trim() || null, bank_account: x.bank_account.trim() || null, ifsc: x.ifsc.trim() || null } }),
  });
  const details = (m: MemberRow) => ui.ask({
    title: m.id === myId ? "Your details" : `${m.name}'s details`,
    sub: `Put right what is wrong. The record says what was changed, not what it was.${m.is_leader ? " The number for signing in here stays the same." : ""}`,
    fields: <>
      <Field label="Name"><input name="name" required maxLength={80} autoComplete="off" defaultValue={m.name} /></Field>
      <Field label={`New phone number, if ${m.phone} is wrong`}><input name="phone" type="tel" inputMode="tel" autoComplete="off" /></Field>
      <Field label="Language"><select name="language" defaultValue={m.language}><option value="kn">Kannada</option><option value="hi">Hindi</option></select></Field>
    </>,
    submit: "Save", done: "Saved", after: again,
    onSubmit: (x) => post(`/members/${encodeURIComponent(m.id)}/details`, { name: x.name, phone: x.phone, language: x.language }),
  });
  const leave = (m: MemberRow) => { let waits: number[] = []; ui.ask({
    title: `${m.name} wants to stop`,
    sub: `She gets no more work, and is not phoned. If she is still owed pay, she is paid first. Then her name, phone number, account and PIN are removed for good. What she made and was paid stays in the record under her LokOS ID only.`,
    fields: <label className="consent full"><input type="checkbox" required /><span>She asked for this herself.</span></label>,
    submit: "Stop and remove her details", done: "Her details are removed",
    after: () => { again(); if (waits.length) ui.toast(`No more work for her. Her details are removed once she is paid for ${waits.length === 1 ? "order" : "orders"} ${waits.join(", ")}.`); },
    onSubmit: async () => {
      waits = (await post<{ waits_for_orders: number[] }>(`/members/${encodeURIComponent(m.id)}/leave`)).waits_for_orders;
    },
  }); };
  const newLeader = () => ui.ask({
    title: `Another leader for ${g.name}`, sub: "She signs in with her own phone number. The leader until now can no longer sign in, and stays a member.",
    fields: <>
      <Field label="New leader"><select name="member" required defaultValue=""><option value="" disabled>Choose one</option>
        {v.members.filter((m) => m.status === "active" && !m.is_leader).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
      <Field label="Temporary password, 8 characters or more"><input name="password" minLength={8} required autoComplete="off" /></Field>
    </>,
    submit: "Change the leader", done: "Changed. Give her the temporary password", after: again,
    onSubmit: async (x) => { await post(`/groups/${encodeURIComponent(g.id)}/leader`, { member_id: x.member, password: x.password }); window.dispatchEvent(new Event("paaludar:accounts")); },
  });
  const upi = () => ui.ask({
    title: "Where you are paid",
    sub: "Your own UPI ID. Only you can add it; once it is set, a change takes effect only after you confirm it with your PIN.",
    fields: <Field label="Your UPI ID"><input name="upi_id" required autoComplete="off" placeholder="name@bank" /></Field>,
    submit: "Save", done: "Saved: your share will be paid there", after: again,
    onSubmit: (x) => api(`/members/${encodeURIComponent(myId!)}/payout-account`, { method: "PUT", body: { upi_id: x.upi_id.trim() } }),
  });

  return (
    <div className="page-col">
      <div className="page-head">
        {back && <button className="btn quiet back" onClick={back}>All groups</button>}
        <h1>{g.name}</h1>
        <p className="soft">{g.village}. {g.delivered_orders < 2 ? "A new group: its first orders give it a smaller, safer share. " : ""}
          {leads ? "Add each member at the group meeting, with her there." : "Members are added by their group leader."}</p>
        {leads && <div className="btns"><button className="btn ink" onClick={addMember}>Add a member</button></div>}
        {bearer && v.members.some((m) => m.status === "active" && !m.is_leader) && <div className="btns"><button className="btn" onClick={newLeader}>Change the leader</button></div>}
      </div>
      <ul className="rows big-rows">{v.members.map((m) => (
        <li key={m.id}>
          <span><b>{m.name}{m.is_leader ? " (leader)" : ""}</b>{" "}
            {m.status === "leaving" ? <Chip>Leaving, once she is paid</Chip> : m.status === "pending" ? <Chip tone="bad">Waiting for her PIN</Chip> : m.pin_locked ? <Chip tone="bad">PIN locked</Chip> : <Chip tone="good">Active</Chip>}
            <span className="soft" style={{ display: "block" }}>{LANG[m.language]}{byCall(" calls", "")}, phone {m.phone}. {capital(rate(m))}. {m.paid_to ? `Paid to ${m.paid_to}` : "No payout account yet"}{m.proposed ? `. New account ${m.proposed} waits for her yes` : ""}.</span>
            <span className="chips">{m.trades.map((x) => <Chip key={x}>{tradeName(x)}</Chip>)}</span></span>
          <span className="row-btns">
            {leads && m.status === "pending" && <button className="btn small" onClick={() => pin(m)}>{m.id === myId ? "Set your own PIN" : "Set her PIN with her"}</button>}
            {(leads || bearer) && (m.status === "active" || m.status === "leaving") && <button className="btn small" onClick={() => pin(m)} aria-label={`New PIN for ${m.name}`}>New PIN</button>}
            {(leads || bearer) && m.proposed && !m.pin_locked && m.proposed_by_leader !== leads && <button className="btn small ink" onClick={() => herAccount(ui, m.name, m.id)}>Confirm her new account</button>}
            {(leads || bearer) && m.paid_to && <button className="btn small" onClick={() => account(m)} aria-label={`Change ${m.name}'s account`}>Change account</button>}
            {leads && m.id === myId && !m.paid_to && <button className="btn small" onClick={upi}>Add your UPI ID</button>}
            {(leads || bearer) && <button className="btn small" onClick={() => details(m)} aria-label={`Correct ${m.name}'s details`}>Correct details</button>}
            {(leads || bearer) && !m.is_leader && m.status !== "leaving" && <button className="btn small quiet" onClick={() => leave(m)} aria-label={`${m.name} wants to stop`}>She wants to stop</button>}
          </span>
        </li>
      ))}</ul>
    </div>
  );
}

export function AccountsPage() {
  const app = useApp(), ui = useUi(), me = app.me;
  const [users, setUsers] = useState<Account[] | null>(null);
  const [version, setVersion] = useState(0);
  const again = useCallback(() => setVersion((x) => x + 1), []);
  useEffect(() => {
    let live = true;
    api<Account[]>("/users").then((r) => live && setUsers(r), (e: Error) => live && ui.toast(e.message, true));
    return () => { live = false; };
  }, [version, ui]);
  const admin = me.user.role === "admin";
  const roles = admin ? ["office_bearer", "leader", "viewer", "admin"] : ["leader", "office_bearer", "viewer"];

  const add = () => ui.ask({
    title: "Add an account", sub: "They choose their own password at the first sign-in.",
    fields: <>
      <Field label="Name"><input name="name" required maxLength={80} autoComplete="off" /></Field>
      <Field label="Role"><select name="role">{roles.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}</select></Field>
      <Field label="Group, for a leader"><select name="member_id"><option value="">None</option>
        {app.groups.filter((g) => g.leader).map((g) => <option key={g.id} value={g.leader!}>Leader of {g.name}</option>)}</select></Field>
      {admin && <Field label="Federation, for an office bearer or viewer"><select name="federation_id">{app.feds.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>}
      <Field label="Phone number (a leader's is taken from her member record if left empty)"><input name="phone" type="tel" inputMode="tel" autoComplete="off" /></Field>
      <Field label="Temporary password, 8 characters or more"><input name="password" minLength={8} required autoComplete="off" /></Field>
    </>,
    submit: "Add account", done: "Account added", after: () => { again(); window.dispatchEvent(new Event("paaludar:accounts")); },
    onSubmit: (x) => post("/users", { name: x.name.trim(), role: x.role, phone: x.phone.trim() || null,
      member_id: x.role === "leader" ? x.member_id || null : null, federation_id: x.federation_id || null, password: x.password }),
  });
  const reset = (u: Account) => ui.ask({
    title: `New password for ${u.name}`, sub: "They choose their own at the next sign-in. Tell them this one in person or on a call.",
    fields: <Field label="Temporary password, 8 characters or more"><input name="password" minLength={8} required autoComplete="off" /></Field>,
    submit: "Reset password", done: "Password reset; their sessions ended", after: again,
    onSubmit: (x) => post(`/users/${u.id}/password`, { password: x.password }),
  });
  const active = (u: Account) => post(`/users/${u.id}/active`, { active: !u.active })
    .then(() => { ui.toast(u.active ? "Switched off; their sessions ended" : "Switched on"); again(); }, (e: Error) => ui.toast(e.message, true));

  return (
    <div className="page-col">
      <div className="page-head">
        <h1>Accounts</h1>
        <p className="soft">{admin ? "Everyone who signs in to the dashboard." : `Who signs in for ${me.user.federation?.name ?? "your federation"}.`} Members have no accounts: they use their calls and PIN.</p>
        <div className="btns"><button className="btn ink" onClick={add}>Add an account</button></div>
      </div>
      {!users ? <p className="soft">Loading</p> : (
        <ul className="rows big-rows">{users.map((u) => (
          <li key={u.id}>
            <span><b>{u.name}</b>{" "}
              {!u.active ? <Chip tone="bad">Switched off</Chip> : u.locked ? <Chip tone="bad">Locked for now</Chip> : u.must_change_password ? <Chip>Has not chosen a password</Chip> : <Chip tone="good">Active</Chip>}
              <span className="soft" style={{ display: "block" }}>{ROLE[u.role]}, {u.phone}</span></span>
            {u.id !== me.user.id && <span className="row-btns">
              <button className="btn small" onClick={() => reset(u)}>Reset password</button>
              <button className="btn small" onClick={() => active(u)}>{u.active ? "Switch off" : "Switch on"}</button>
            </span>}
          </li>
        ))}</ul>
      )}
    </div>
  );
}

export function RecordCheck() {
  const [r, setR] = useState<{ entries: number; intact: boolean; first_bad_seq: number | null } | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api<typeof r>("/ledger/verify").then(setR, (e: Error) => setErr(e.message)); }, []);
  if (err) return <p className="bad">{err}</p>;
  if (!r) return <p className="soft">Checking every entry</p>;
  return (
    <div className="dlg-form">
      <p className="record-verdict">{r.intact ? "The record is intact." : `The record was changed at entry ${r.first_bad_seq}.`}</p>
      <p>{n(r.entries)} entries: every SHG and member added, every split, call, count, vote and payment. Each entry is sealed with the one before it,
        and Paaludar has just checked every seal again: {r.intact ? "nothing has been changed or removed." : "this one no longer matches, so it was changed after it was written."}</p>
    </div>
  );
}

export function ChangePassword({ me, signedIn, signOut }: { me: Me; signedIn: (m: Me) => void; signOut: () => void }) {
  const [error, setError] = useState("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    if (d.new !== d.again) { setError("The two new passwords differ."); return; }
    try { signedIn(await post<Me>("/auth/password", { current: d.current, new: d.new })); }
    catch (err) { setError((err as Error).message); }
  };
  return (
    <section className="signin" aria-labelledby="cp-h">
      <div>
        <h1 id="cp-h">Choose your password</h1>
        <p className="soft" style={{ marginTop: 8 }}>{me.user.name}, someone else set your password. Choose your own before you go on: 8 characters or more.</p>
      </div>
      <form onSubmit={submit}>
        <Field label="Password you were given"><input name="current" type="password" autoComplete="current-password" required /></Field>
        <Field label="New password"><input name="new" type="password" autoComplete="new-password" minLength={8} required /></Field>
        <Field label="New password again"><input name="again" type="password" autoComplete="new-password" minLength={8} required /></Field>
        <p className="err" role="alert">{error}</p>
        <button className="btn ink">Save and go on</button>
        <button className="btn quiet" type="button" onClick={signOut}>Sign out</button>
      </form>
    </section>
  );
}
