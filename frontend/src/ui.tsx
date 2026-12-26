// The pieces every screen uses: a toast, one dialog at a time (a form or a sheet), a side panel,
// and act(), which runs a change, says it worked and reloads the view.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

export interface AskOpts {
  title: string;
  sub?: ReactNode;
  fields?: ReactNode;
  submit: string;
  dismiss?: string; // "Cancel" unless given
  busy?: string;
  done?: string;
  wide?: boolean;
  onSubmit: (data: Record<string, string>, fd: FormData) => unknown;
  after?: () => void;
}

export interface Ui {
  toast: (msg: string, err?: boolean) => void;
  ask: (o: AskOpts) => void;
  sheet: (title: string, sub: ReactNode, body: ReactNode, wide?: boolean) => void;
  close: () => void;
  act: (fn: () => Promise<unknown>, ok?: string) => Promise<void>;
  reload: () => void;
}

const UiContext = createContext<Ui | null>(null);
export const useUi = () => {
  const ui = useContext(UiContext);
  if (!ui) throw new Error("useUi outside UiProvider");
  return ui;
};

type ModalState = { kind: "ask"; o: AskOpts; key: number } | { kind: "sheet"; title: string; sub: ReactNode; body: ReactNode; wide: boolean; key: number };

export function UiProvider({ reload, children }: { reload: () => void; children: ReactNode }) {
  const [toast, setToast] = useState<{ msg: string; err: boolean; key: number } | null>(null);
  const [modal, setModal] = useState<ModalState | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const seq = useRef(0);

  const ui = useMemo<Ui>(() => {
    const showToast = (msg: string, err = false) => {
      setToast({ msg, err, key: ++seq.current });
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setToast(null), err ? 7000 : 3500);
    };
    return {
      toast: showToast,
      ask: (o) => setModal({ kind: "ask", o, key: ++seq.current }),
      sheet: (title, sub, body, wide = false) => setModal({ kind: "sheet", title, sub, body, wide, key: ++seq.current }),
      close: () => setModal(null),
      reload,
      act: async (fn, ok) => {
        try { await fn(); if (ok) showToast(ok); reload(); }
        catch (e) { showToast((e as Error).message, true); }
      },
    };
  }, [reload]);

  return (
    <UiContext.Provider value={ui}>
      {children}
      {modal?.kind === "ask" && <AskDialog key={modal.key} o={modal.o} ui={ui} />}
      {modal?.kind === "sheet" && (
        <Modal key={modal.key} title={modal.title} sub={modal.sub} wide={modal.wide} onClose={ui.close}>
          {modal.body}
          <div className="dlg-row"><button className="btn" type="button" onClick={ui.close}>Close</button></div>
        </Modal>
      )}
      {toast && <div key={toast.key} className={`toast${toast.err ? " err" : ""}`} role={toast.err ? "alert" : "status"}>{toast.msg}</div>}
    </UiContext.Provider>
  );
}

export function Modal({ title, sub, wide, onClose, children }: { title: string; sub?: ReactNode; wide?: boolean; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    if (!d.open) d.showModal();
    const closed = () => onClose();
    d.addEventListener("close", closed);
    return () => d.removeEventListener("close", closed);
  }, [onClose]);
  return (
    <dialog ref={ref} className={`dlg${wide ? " wide" : ""}`} aria-labelledby="dlg-h">
      <h2 id="dlg-h">{title}</h2>
      {sub && <p className="dlg-sub">{sub}</p>}
      {children}
    </dialog>
  );
}

const doneText = (submit: string) => submit.replace(/^Save /, "Saved ").replace(/^Record /, "Recorded ");

function AskDialog({ o, ui }: { o: AskOpts; ui: Ui }) {
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const data = Object.fromEntries([...fd.entries()].map(([k, v]) => [k, typeof v === "string" ? v : ""]));
    setBusy(true);
    try {
      await o.onSubmit(data, fd);
      ui.close();
      ui.toast(o.done ?? doneText(o.submit));
      ui.reload();
      o.after?.();
    } catch (err) {
      ui.toast((err as Error).message, true);
      setBusy(false);
    }
  };
  return (
    <Modal title={o.title} sub={o.sub} wide={o.wide} onClose={ui.close}>
      <form className={`dlg-form${o.wide ? " grid" : ""}`} onSubmit={submit}>
        {o.fields}
        <div className="dlg-row">
          <button className="btn quiet" type="button" onClick={ui.close}>{o.dismiss ?? "Cancel"}</button>
          <button className="btn ink" disabled={busy}>{busy && o.busy ? o.busy : o.submit}</button>
        </div>
      </form>
    </Modal>
  );
}

/** A labelled field: the label wraps its control. */
export function Field({ label, full, children }: { label: ReactNode; full?: boolean; children: ReactNode }) {
  return <label className={`field${full ? " full" : ""}`}>{label}{children}</label>;
}

export function Drawer({ title, sub, onClose, children }: { title: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  const close = useCallback(() => onClose(), [onClose]);
  useEffect(() => {
    ref.current?.focus();
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("dialog[open]")) close(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [close]);
  return (
    <>
      <div className="scrim" onClick={close} />
      <aside className="drawer" ref={ref} tabIndex={-1} aria-labelledby="drawer-h">
        <div className="drawer-head">
          <div><h2 id="drawer-h">{title}</h2>{sub && <p className="soft">{sub}</p>}</div>
          <button className="btn small" type="button" onClick={close}>Close</button>
        </div>
        {children}
      </aside>
    </>
  );
}

/** Label and value pairs, skipping empty values. */
export function Facts({ rows }: { rows: [ReactNode, ReactNode | null | undefined | false][] }) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== false && v !== "");
  if (!shown.length) return null;
  return (
    <dl className="dfacts">
      {shown.map(([k, v], i) => <div key={i}><dt>{k}</dt><dd>{v}</dd></div>)}
    </dl>
  );
}

export function Chip({ tone, children }: { tone?: "good" | "bad" | "yours"; children: ReactNode }) {
  return <span className={`chip${tone ? " " + tone : ""}`}>{children}</span>;
}
