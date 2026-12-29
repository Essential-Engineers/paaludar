export const n = (x: number | null | undefined) => Number(x || 0).toLocaleString("en-IN");

/** Paise to "₹1,34,112" or "₹68,351.40". */
export const inr = (paise: number) =>
  "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });

/** A rupee string the server already formatted ("68,351.40"). */
export const rs = (s: string | null | undefined) => "₹" + (s ?? "0");

/** "1,34,112.50" typed by a person, to paise. */
export const toPaise = (x: FormDataEntryValue | string | null | undefined) =>
  Math.round(parseFloat(String(x ?? "0").replace(/,/g, "") || "0") * 100);

/** Paise to the plain number a rupee field shows ("400" or "18.5"). */
export const rupeeValue = (paise: number) => String(paise / 100);

/** The date in India at a moment. */
const indiaDay = (t: number) => new Date(t + 330 * 60_000).toISOString().slice(0, 10);

/** A plain date as it is; a time from the server (UTC) as the date in India at that moment. */
const at = (iso: string) => new Date((iso.length > 10 ? indiaDay(Date.parse(iso)) : iso) + "T12:00:00");

/** "Sunday, 20 December" */
export function dayTitle(iso: string) {
  const d = at(iso);
  return `${d.toLocaleDateString("en-IN", { weekday: "long" })}, ${d.toLocaleDateString("en-IN", { day: "numeric", month: "long" })}`;
}

/** "10 January" */
export const shortDate = (iso: string) => at(iso).toLocaleDateString("en-IN", { day: "numeric", month: "long" });

/** Today's date in India, as the server counts days. */
export const todayIndia = () => indiaDay(Date.now());

let calls = true;
/** Set at sign-in: does this site phone members? */
export const setCalls = (on: boolean) => { calls = on; };
/** The words for a site that phones members, or for one where the leader asks them herself. */
export const byCall = <T,>(on: T, off: T): T => (calls ? on : off);

export const capital = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

/** "Savitha, Rekha and Asha" */
export function names(xs: string[]) {
  if (xs.length < 2) return xs.join("");
  return `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}

export const plural = (count: number, one: string, many = one + "s") => `${n(count)} ${count === 1 ? one : many}`;

/** "" for the order itself, "second round" and so on for a later round. */
const NTH = ["", "", "second", "third", "fourth", "fifth", "sixth"];
export const roundName = (k: number) => (k > 1 ? `${NTH[k] ?? `${k}th`} round` : "");

export const LANG: Record<string, string> = { kn: "Kannada", hi: "Hindi", en: "English" };

export const ROLE: Record<string, string> = {
  admin: "Platform admin", office_bearer: "Office bearer", leader: "Group leader", viewer: "Viewer, read only",
};

/** Money typed in a rupee field: digits, commas, up to two decimals. */
export const RUPEES = { inputMode: "decimal" as const, required: true, pattern: "[0-9,]+(\\.[0-9]{1,2})?" };
