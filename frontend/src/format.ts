export const n = (x: number | null | undefined) => Number(x || 0).toLocaleString("en-IN");

/** Paise to "₹1,34,112" or "₹68,351.40". */
export const inr = (paise: number) =>
  "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });

/** A rupee string the server already formatted ("68,351.40"). */
export const rs = (s: string | undefined) => "₹" + (s ?? "0");

const at = (iso: string) => new Date(iso + "T12:00:00");

/** "Sunday, 20 December" */
export function dayTitle(iso: string) {
  const d = at(iso);
  const weekday = d.toLocaleDateString("en-IN", { weekday: "long" });
  const date = d.toLocaleDateString("en-IN", { day: "numeric", month: "long" });
  return `${weekday}, ${date}`;
}

/** "10 January" */
export const shortDate = (iso: string) => at(iso).toLocaleDateString("en-IN", { day: "numeric", month: "long" });

/** Today's date in India, as the server counts days. */
export const todayIndia = () => new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);

export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** "Savitha, Rekha and Asha" */
export function names(xs: string[]) {
  if (xs.length < 2) return xs.join("");
  return `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}

export const plural = (count: number, one: string, many = one + "s") => `${n(count)} ${count === 1 ? one : many}`;
