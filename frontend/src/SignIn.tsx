import { useState, type ComponentType, type FormEvent } from "react";
import { post } from "./api";
import type { Me } from "./types";
import { Field } from "./ui";

export function SignIn({ signedIn, Extra }: { signedIn: (me: Me) => void; Extra?: ComponentType<{ signedIn: (me: Me) => void }> }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.currentTarget)) as { phone: string; password: string };
    if (!d.phone.trim() || !d.password) { setError("Enter your phone number and password."); return; }
    setBusy(true);
    try { signedIn(await post<Me>("/auth/login", d)); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  };

  return (
    <section className="signin" aria-labelledby="si-h">
      <div>
        <h1 id="si-h">Sign in</h1>
        <p className="soft" style={{ marginTop: 8 }}>For office bearers, leaders and viewers. Members take part by phone.</p>
      </div>
      <form onSubmit={submit} noValidate>
        <Field label="Phone number"><input name="phone" type="tel" inputMode="tel" autoComplete="username" placeholder="98450 12345" required autoFocus /></Field>
        <Field label="Password"><input name="password" type="password" autoComplete="current-password" required /></Field>
        <p className="err" role="alert">{error}</p>
        <button className="btn ink" disabled={busy}>{busy ? "Signing in" : "Sign in"}</button>
      </form>
      {Extra && <Extra signedIn={signedIn} />}
    </section>
  );
}
