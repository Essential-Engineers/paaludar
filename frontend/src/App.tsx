import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, onSignedOut, post, setCsrf } from "./api";
import { AppContext, type AppCtx, type Page } from "./appContext";
import { EXTRAS_EVENT, readExtras, type Extras } from "./extras";
import { FederationHome } from "./federation";
import { ROLE, todayIndia, setCalls } from "./format";
import { ICON, Mark, Picker } from "./layout";
import { Languages } from "./lang/Languages";
import { LeaderHome } from "./leader";
import { NewOrder } from "./neworder";
import { AccountsPage, ChangePassword, GroupsPage, RecordCheck } from "./people";
import { FederationsPage, RequestsPage, RequestsWaiting } from "./requests";
import { SignIn } from "./SignIn";
import type { Federation, FederationView, GroupRow, LeaderView, Me, OrderSummary, TodayItem, Trade } from "./types";
import { UiProvider, useUi } from "./ui";

type View = { kind: "federation"; v: FederationView } | { kind: "leader"; v: LeaderView };
type NavItem = [string, () => void, boolean];

interface Lists { orders: OrderSummary[]; groups: GroupRow[]; feds: Federation[]; trades: Trade[] }

async function fetchLists(): Promise<Lists> {
  const [orders, groups, feds, trades] = await Promise.all([
    api<OrderSummary[]>("/orders"), api<GroupRow[]>("/groups"), api<Federation[]>("/federations"), api<Trade[]>("/trades").catch(() => []),
  ]);
  return { orders, groups, feds, trades };
}

const param = (k: string) => new URL(location.href).searchParams.get(k);

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined); // undefined while checking the session
  const [extras, setExtras] = useState<Extras>(readExtras);
  const [day, setDay] = useState(() => param("day") || todayIndia());
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((x) => x + 1), []);

  const signedIn = useCallback((m: Me) => { setCalls(m.calls); setCsrf(m.csrf); setMe(m); }, []);
  const signOut = useCallback(async () => {
    await post("/auth/logout").catch(() => undefined);
    setCsrf(""); setMe(null);
    history.replaceState(null, "", location.pathname);
  }, []);

  useEffect(() => {
    api<Me>("/auth/me").then(signedIn, () => setMe(null));
    const off = onSignedOut(() => setMe(null));
    const on = () => setExtras(readExtras());
    window.addEventListener(EXTRAS_EVENT, on);
    return () => { off(); window.removeEventListener(EXTRAS_EVENT, on); };
  }, [signedIn]);

  const Bar = extras.Bar;
  return (
    <UiProvider reload={reload}>
      {Bar && <Bar me={me ?? null} day={day} setDay={setDay} signedIn={signedIn} />}
      {me === undefined && <Gate><p className="empty soft">Loading</p></Gate>}
      {me === null && <Gate><SignIn signedIn={signedIn} Extra={extras.SignInExtra} /></Gate>}
      {me?.user.must_change_password && <Gate><ChangePassword me={me} signedIn={signedIn} signOut={signOut} /></Gate>}
      {me && !me.user.must_change_password && <SignedIn key={me.user.id} me={me} day={day} version={version} extras={extras} signOut={signOut} />}
    </UiProvider>
  );
}

/** Signed out: the form beside a length of silk. */
function Gate({ children }: { children: ReactNode }) {
  return (
    <div className="gate">
      <header className="gate-cloth"><a className="brand" href="/"><Mark />Paaludar</a><p><span>One order.</span> <span>Many hands.</span></p></header>
      <main className="gate-main" id="main"><Languages />{children}<p className="soft draft-note">This translation is a draft. If it differs, the English text applies.</p></main>
    </div>
  );
}

const IN_BAR = 4; // on a phone, the pages past this are under Menu

function Rail({ nav, me, signOut }: { nav: NavItem[]; me: Me; signOut: () => void }) {
  const [open, setOpen] = useState(false);
  const item = ([label, fn, here]: NavItem) => (
    <button key={label} className="nav" aria-current={here ? "page" : undefined} onClick={() => { setOpen(false); fn(); }}>{ICON[label]}{label}</button>
  );
  const more = nav.slice(IN_BAR);
  return (
    <header className="rail">
      <a className="brand" href="/"><Mark />Paaludar</a>
      <nav aria-label="Main">
        {nav.slice(0, IN_BAR).map(item)}
        {more.length > 0 && <>
          <div className={`extra${open ? " open" : ""}`}>{more.map(item)}</div>
          <button className="nav menu" aria-expanded={open} onClick={() => setOpen(!open)}>{ICON.Menu}Menu</button>
        </>}
      </nav>
      <div className="who"><Languages /><b>{me.user.name}</b><small>{ROLE[me.user.role]}</small><button className="btn quiet" onClick={signOut}>Sign out</button></div>
    </header>
  );
}

function SignedIn({ me, day, version, extras, signOut }: { me: Me; day: string; version: number; extras: Extras; signOut: () => void }) {
  const ui = useUi();
  const role = me.user.role, isLeader = role === "leader";
  const [page, setPage] = useState<Page>("home");
  const [lists, setLists] = useState<Lists | null>(null);
  const [orderId, setOrderId] = useState<number | null>(() => Number(param("order")) || null);
  const [groupId, setGroupId] = useState<string | null>(param("group"));
  const [view, setView] = useState<View | null>(null);
  const [today, setToday] = useState<TodayItem[] | null>(null);
  const [error, setError] = useState("");

  const apply = useCallback((l: Lists) => {
    setLists(l);
    setOrderId((id) => (l.orders.some((o) => o.id === id) ? id : l.orders[0]?.id ?? null));
  }, []);
  const load = useCallback(() => fetchLists().then(apply), [apply]);

  // A split adds groups to an order, so the lists are fetched again whenever the view is.
  useEffect(() => {
    let live = true;
    fetchLists().then((l) => live && apply(l), (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [version, apply]);

  const order = lists?.orders.find((o) => o.id === orderId);
  const myGroups = me.groups.filter((g) => order?.groups.includes(g.id));
  const group = isLeader ? (myGroups.find((g) => g.id === groupId) ?? myGroups[0])?.id : undefined;

  useEffect(() => {
    if (!order || (isLeader && !group)) return;
    let live = true;
    const q = new URLSearchParams({ order_id: String(order.id), day });
    const path = isLeader ? `/dashboard/leader?${q}&group_id=${encodeURIComponent(group!)}` : `/dashboard/federation?${q}`;
    api<FederationView | LeaderView>(path).then(
      (v) => { if (live) { setError(""); setView(isLeader ? { kind: "leader", v: v as LeaderView } : { kind: "federation", v: v as FederationView }); } },
      (e: ApiError) => live && setError(e.message),
    );
    const feed = isLeader ? `/dashboard/leader/today?${q}&group_id=${encodeURIComponent(group!)}` : `/dashboard/federation/today?${q}`;
    api<TodayItem[]>(feed).then((t) => live && setToday(t), () => live && setToday(null));
    const u = new URL(location.href);
    u.searchParams.set("order", String(order.id));
    if (group) u.searchParams.set("group", group); else u.searchParams.delete("group");
    if (extras.Bar && day !== todayIndia()) u.searchParams.set("day", day); else u.searchParams.delete("day");
    history.replaceState(null, "", u);
    return () => { live = false; };
  }, [order, group, isLeader, day, version, extras.Bar]);

  const ctx = useMemo<AppCtx | null>(() => lists && {
    me, readOnly: role === "viewer" || role === "admin", ...lists, day, extras,
    go: setPage, refresh: load, showOrder: (id: number) => setOrderId(id),
  }, [lists, me, role, day, extras, load]);

  const nav: NavItem[] = [
    ["Today", () => setPage("home"), page === "home"],
    ...(role === "office_bearer" ? [["New order", () => setPage("new-order"), page === "new-order"] as NavItem] : []),
    ...(role === "admin" || role === "office_bearer" ? [["Requests", () => setPage("requests"), page === "requests"] as NavItem] : []),
    [isLeader ? "My group" : "Groups", () => setPage("groups"), page === "groups"],
    ...(role === "admin" ? [["Federations", () => setPage("federations"), page === "federations"] as NavItem] : []),
    ...(role === "admin" || role === "office_bearer" ? [["Accounts", () => setPage("accounts"), page === "accounts"] as NavItem] : []),
    ...(!isLeader ? [["Check the record", () => ui.sheet("Check the record", "Every entry in Paaludar's record, checked again now.", <RecordCheck />), false] as NavItem] : []),
  ];
  const picker = order && <Picker orderId={order.id} groupId={group} setGroup={isLeader ? setGroupId : undefined} />;
  const shown = view && view.v.order.id === order?.id ? view : null;

  return (
    <div className="frame">
      <Rail nav={nav} me={me} signOut={signOut} />
      <main className="page" id="main">
        {error && <p className="err" role="alert">{error}</p>}
        {!ctx ? <p className="empty soft">Loading</p> : (
          <AppContext.Provider value={ctx}>
            {page === "new-order" && <NewOrder />}
            {page === "groups" && <GroupsPage />}
            {page === "accounts" && <AccountsPage />}
            {page === "requests" && <RequestsPage />}
            {page === "federations" && <FederationsPage />}
            {page === "home" && <>
              {role === "office_bearer" && <RequestsWaiting version={version} />}
              {(!order || (isLeader && !group)) && <NoOrder role={role} go={setPage} />}
              {order && (!isLeader || group) && <>
                {shown?.kind === "federation" && <FederationHome key={order.id} v={shown.v} today={today} picker={picker} />}
                {shown?.kind === "leader" && <LeaderHome key={`${order.id} ${group}`} v={shown.v} today={today} picker={picker} />}
                {!shown && <p className="empty soft">Loading</p>}
              </>}
            </>}
          </AppContext.Provider>
        )}
      </main>
    </div>
  );
}

function NoOrder({ role, go }: { role: Me["user"]["role"]; go: (p: Page) => void }) {
  if (role === "leader") return (
    <div className="empty"><h1>Your group is not on an order yet</h1>
      <p className="soft">Add your group's members now, so the next order can count them.</p>
      <div><button className="btn ink" onClick={() => go("groups")}>Your group's members</button></div></div>
  );
  if (role === "office_bearer") return (
    <div className="empty"><h1>No orders yet</h1><div><button className="btn ink" onClick={() => go("new-order")}>New order</button></div></div>
  );
  return <div className="empty"><h1>No orders for you to see yet</h1></div>;
}
