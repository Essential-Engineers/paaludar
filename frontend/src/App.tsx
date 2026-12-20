import { useCallback, useEffect, useState } from "react";
import { api, ApiError, onSignedOut, setCsrf } from "./api";
import { EXTRAS_EVENT, readExtras, type Extras } from "./extras";
import { todayIndia } from "./format";
import { FederationHome, LeaderHome, Picker } from "./Home";
import { SignIn } from "./SignIn";
import type { FederationView, LeaderView, Me, OrderSummary } from "./types";

type View = { kind: "federation"; v: FederationView } | { kind: "leader"; v: LeaderView };

const ROLE: Record<Me["user"]["role"], string> = {
  admin: "Platform admin", office_bearer: "Office bearer", leader: "Group leader", viewer: "Viewer, read only",
};

const param = (k: string) => new URL(location.href).searchParams.get(k);

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined); // undefined while checking the session
  const [extras, setExtras] = useState<Extras>(readExtras);
  const [day, setDay] = useState(todayIndia);
  const [orders, setOrders] = useState<OrderSummary[] | null>(null);
  const [orderId, setOrderId] = useState<number | null>(() => Number(param("order")) || null);
  const [groupId, setGroupId] = useState<string | null>(param("group"));
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState("");

  const signedIn = useCallback((m: Me) => { setCsrf(m.csrf); setMe(m); setView(null); setOrders(null); }, []);

  useEffect(() => {
    api<Me>("/auth/me").then(signedIn, () => setMe(null));
    const off = onSignedOut(() => setMe(null));
    const on = () => setExtras(readExtras());
    window.addEventListener(EXTRAS_EVENT, on);
    return () => { off(); window.removeEventListener(EXTRAS_EVENT, on); };
  }, [signedIn]);

  // The orders this person may see; keep the one in the address if it is among them.
  useEffect(() => {
    if (!me) return;
    let live = true;
    api<OrderSummary[]>("/orders").then((xs) => {
      if (!live) return;
      setOrders(xs);
      setOrderId((id) => (xs.some((o) => o.id === id) ? id : xs[0]?.id ?? null));
    }, (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [me]);

  const isLeader = me?.user.role === "leader";
  const order = orders?.find((o) => o.id === orderId);
  const myGroups = me?.groups.filter((g) => order?.groups.includes(g.id)) ?? [];
  const group = isLeader ? (myGroups.find((g) => g.id === groupId) ?? myGroups[0])?.id : undefined;

  useEffect(() => {
    if (!me || !order || (isLeader && !group)) return;
    let live = true;
    const q = new URLSearchParams({ order_id: String(order.id), day });
    const path = isLeader ? `/dashboard/leader?${q}&group_id=${encodeURIComponent(group!)}` : `/dashboard/federation?${q}`;
    api<FederationView | LeaderView>(path).then(
      (v) => { if (live) { setError(""); setView(isLeader ? { kind: "leader", v: v as LeaderView } : { kind: "federation", v: v as FederationView }); } },
      (e: ApiError) => live && setError(e.message),
    );
    const u = new URL(location.href);
    u.searchParams.set("order", String(order.id));
    if (group) u.searchParams.set("group", group); else u.searchParams.delete("group");
    history.replaceState(null, "", u);
    return () => { live = false; };
  }, [me, order, group, isLeader, day]);

  const signOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    setCsrf(""); setMe(null); setView(null); setOrders(null);
  };

  const Bar = extras.Bar;
  return (
    <>
      {Bar && <Bar me={me ?? null} day={day} setDay={setDay} signedIn={signedIn} />}
      <header className="top">
        <div className="top-in">
          <span className="brand">Paaludar</span>
          {me && (
            <nav aria-label="Main">
              <a href="/app/" aria-current="page">Today</a>
              <a href={orderId ? `/dashboard?order=${orderId}` : "/dashboard"}>Full dashboard</a>
            </nav>
          )}
          {me && (
            <span className="who">
              <span title={ROLE[me.user.role]}>{me.user.name}</span>
              <button className="btn quiet" onClick={signOut}>Sign out</button>
            </span>
          )}
        </div>
      </header>
      <main className="page" id="main">
        {me === undefined && <p className="empty soft">Loading</p>}
        {me === null && <SignIn signedIn={signedIn} />}
        {me?.user.must_change_password && (
          <div className="empty"><h1>Choose a new password</h1><p>Set it on the <a href="/dashboard">full dashboard</a>, then come back here.</p></div>
        )}
        {me && !me.user.must_change_password && (
          <>
            {error && <p className="err" role="alert">{error}</p>}
            {orders && (!order || (isLeader && !group)) && <NoOrder role={me.user.role} />}
            {orders && order && (!isLeader || group) && (
              <Picker me={me} orders={orders} orderId={order.id} setOrder={setOrderId}
                groupId={group} setGroup={isLeader ? setGroupId : undefined} />
            )}
            {view?.kind === "federation" && <FederationHome v={view.v} readOnly={me.user.role === "viewer" || me.user.role === "admin"} />}
            {view?.kind === "leader" && <LeaderHome v={view.v} me={me} />}
          </>
        )}
      </main>
    </>
  );
}

function NoOrder({ role }: { role: Me["user"]["role"] }) {
  if (role === "leader") return (
    <div className="empty"><h1>Your group is not on an order yet</h1>
      <p className="soft">Add your group's members on the <a href="/dashboard">full dashboard</a>, so the next order can count them.</p></div>
  );
  if (role === "office_bearer") return (
    <div className="empty"><h1>No orders yet</h1><p className="soft">New orders are added on the <a href="/dashboard">full dashboard</a> for now.</p></div>
  );
  return <div className="empty"><h1>No orders for you to see yet</h1></div>;
}
