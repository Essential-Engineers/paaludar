import { useState, type FormEvent } from "react";
import { api } from "./api";
import type { Me } from "./types";

export function SignIn({ signedIn }: { signedIn: (me: Me) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.currentTarget)) as { phone: string; password: string };
    if (!d.phone.trim() || !d.password) { setError("Enter your phone number and password."); return; }
    setBusy(true);
    try { signedIn(await api<Me>("/auth/login", { method: "POST", body: d })); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };

  return (
    <section className="signin" aria-labelledby="si-h">
      <div>
        <h1 id="si-h">Sign in</h1>
        <p className="soft" style={{ marginTop: 8 }}>For office bearers, leaders and viewers. Members take part by phone.</p>
      </div>
      <form onSubmit={submit} noValidate>
        <label className="field">Phone number
          <input name="phone" type="tel" inputMode="tel" autoComplete="username" required />
        </label>
        <label className="field">Password
          <input name="password" type="password" autoComplete="current-password" required />
        </label>
        <p className="err" role="alert">{error}</p>
        <button className="btn ink" disabled={busy}>{busy ? "Signing in" : "Sign in"}</button>
      </form>
    </section>
  );
}
