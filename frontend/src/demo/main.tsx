// The demo bar: one click to switch between the simulated accounts, and a day picker. Built as its
// own file (assets/demo-*.js); the server adds it to the page and serves it only with PAALUDAR_DEMO.
// Styles are inline so the main stylesheet carries nothing of it.

import { useEffect, useState, type CSSProperties } from "react";
import { api } from "../api";
import { EXTRAS_EVENT, type BarProps } from "../extras";

interface DemoUser { id: number; name: string }

const bar: CSSProperties = {
  background: "#17171c", color: "#ffffff", fontSize: 15, display: "flex", flexWrap: "wrap",
  alignItems: "center", gap: "8px 20px", padding: "8px 24px",
};
const control: CSSProperties = {
  font: "inherit", minHeight: 40, padding: "4px 10px", borderRadius: 10, border: "2px solid #ffffff",
  background: "#17171c", color: "#ffffff",
};

function DemoBar({ me, day, setDay, signedIn }: BarProps) {
  const [users, setUsers] = useState<DemoUser[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { api<DemoUser[]>("/auth/demo-users").then(setUsers, () => setUsers([])); }, []);

  const pick = async (id: number) => {
    try { setError(""); signedIn(await api("/auth/demo-login", { method: "POST", body: { user_id: id } })); }
    catch (e) { setError((e as Error).message); }
  };

  return (
    <div style={bar} role="region" aria-label="Demo controls">
      <strong>Demo</strong>
      <label style={{ display: "flex", alignItems: "center", gap: 8 }}>Signed in as
        <select style={control} value={me?.user.id ?? ""} onChange={(e) => pick(Number(e.target.value))}>
          {!me && <option value="">Choose an account</option>}
          {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
      </label>
      <label style={{ display: "flex", alignItems: "center", gap: 8 }}>Day
        <input style={control} type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
      </label>
      <span style={{ marginLeft: "auto", opacity: 0.85 }}>Simulated data. Never use it for real members.</span>
      {error && <span role="alert">{error}</span>}
    </div>
  );
}

window.paaludarExtras = { ...window.paaludarExtras, Bar: DemoBar };
window.dispatchEvent(new Event(EXTRAS_EVENT));
