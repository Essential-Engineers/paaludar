// Same-origin JSON calls. The session is an HttpOnly cookie; every change carries the session's
// CSRF token in a header. Only the chosen language is kept in localStorage.

let csrf = "";
export const setCsrf = (token: string) => { csrf = token; };

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const listeners = new Set<() => void>();
/** Called when the server says the session has ended (401), so the app can show sign-in. */
export const onSignedOut = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };

async function reply<T>(r: Response, path: string): Promise<T> {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "/auth/me" && path !== "/auth/login") listeners.forEach((fn) => fn());
    const d = (data as { detail?: unknown }).detail;
    const msg = Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : typeof d === "string" ? d : `Request failed (${r.status})`;
    throw new ApiError(msg, r.status);
  }
  return data as T;
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const r = await fetch(path, {
    method: opts.method ?? "GET",
    headers: { "Content-Type": "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}) },
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    credentials: "same-origin",
  });
  return reply<T>(r, path);
}

/** A form with files: the browser sets the content type. */
export async function send<T = unknown>(path: string, fd: FormData): Promise<T> {
  const r = await fetch(path, { method: "POST", body: fd, headers: csrf ? { "X-CSRF-Token": csrf } : {}, credentials: "same-origin" });
  return reply<T>(r, path);
}

export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
