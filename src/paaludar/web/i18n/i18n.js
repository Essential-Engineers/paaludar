// Puts the app's words in the reader's language. English is the source: each sentence in the code is
// its own key, with {0}, {1} for the parts that change ("{0} pieces, due {1}"). The words for a
// language are in <part>.<code>.json beside this file; a sentence with none is shown in English.
// Used by the dashboard (frontend/src/jsx-runtime.ts) and, as it is, by the public pages.

export const LANGUAGES = [
  ["en", "English"], ["hi", "हिन्दी"], ["kn", "ಕನ್ನಡ"], ["ta", "தமிழ்"], ["te", "తెలుగు"], ["ml", "മലയാളം"],
  ["mr", "मराठी"], ["bn", "বাংলা"], ["gu", "ગુજરાતી"], ["pa", "ਪੰਜਾਬੀ"], ["or", "ଓଡ଼ିଆ"], ["ne", "नेपाली"],
];
const KEY = "paaludar-language"; // the only thing kept in the browser; no account detail goes here

/** ?lang= in the address wins (a poster's link can open in its language), then the last choice. */
function chosen() {
  const known = (c) => LANGUAGES.some(([code]) => code === c);
  const asked = new URLSearchParams(location.search).get("lang");
  try {
    if (known(asked)) localStorage.setItem(KEY, asked);
    const kept = localStorage.getItem(KEY);
    return known(asked) ? asked : known(kept) ? kept : "en";
  } catch { return known(asked) ? asked : "en"; }
}
export const lang = chosen();
document.documentElement.lang = lang;

/** Keeps the choice and opens the page again in it. */
export function choose(code) {
  try { localStorage.setItem(KEY, code); } catch { /* private window: the address carries it */ }
  const u = new URL(location.href);
  u.searchParams.set("lang", code);
  location.replace(u);
  if (u.href === location.href) location.reload();
}

// Tests set this before the page loads, to list the sentences no language has.
const misses = globalThis.__untranslated;
export let active = lang !== "en" || Boolean(misses);

const STOP = /[.?!] (?=[A-Z{\ue000-\uf8ff₹\d])/; // where one sentence ends and another begins
const exact = new Map();
let patterns = []; // the most specific first
const seen = new Map();
const squash = (s) => s.replace(/\s+/g, " ").trim();
const literal = (s) => s.replace(/\{\d+\}/g, "");

export function add(words) {
  for (const [en, own] of Object.entries(words)) {
    if (!en.includes("{")) { exact.set(en, own); continue; }
    const order = [];
    const source = en.split(/(\{\d+\})/).filter(Boolean).map((p, i, all) => {
      if (/^\{\d+\}$/.test(p)) {
        order.push(p);
        // Of two side by side ("344", ", 12 today") the first ends where the second's comma is.
        return /^\{/.test(all[i + 1] ?? "") ? "((?:(?!, |; | \\(|\\. )[\\s\\S])*)" : "([\\s\\S]*?)";
      }
      return p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }).join("");
    const parts = literal(en).replace(/[^A-Za-z]/g, "");
    // An empty part at either end leaves no space beside it.
    const re = source.replace(/ \(\[\\s\\S\]\*\?\)$/, "(?: ([\\s\\S]*?))?").replace(/^\(\[\\s\\S\]\*\?\) /, "(?:([\\s\\S]*?) )?");
    patterns.push({ re: new RegExp(`^${re}$`), order, own, weight: parts.length, whole: STOP.test(en), hint: en.split(/\{\d+\}/).sort((a, b) => b.length - a.length)[0], joiner: en === "{0} and {1}" });
  }
  patterns.sort((a, b) => b.weight - a.weight);
  seen.clear();
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DATE = new RegExp(`^(\\w+day, )?(\\d{1,2}) (${MONTHS.join("|")})(?: (\\d{4}))?$`);
const locale = `${lang}-IN-u-nu-latn`;
function date(s) {
  const m = DATE.exec(s);
  if (!m) return null;
  const d = new Date(Number(m[4] ?? 2028), MONTHS.indexOf(m[3]), Number(m[2]), 12);
  const names = DAYS[lang]?.map((x) => x.split(" "));
  const day = names ? `${m[2]} ${names[0][d.getMonth()]}${m[4] ? ` ${m[4]}` : ""}` : d.toLocaleDateString(locale, { day: "numeric", month: "long", ...(m[4] ? { year: "numeric" } : {}) });
  if (!m[1]) return day;
  const week = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"].indexOf(m[1].slice(0, -2));
  if (names) return `${names[1][week]}, ${day}`;
  return `${new Date(2028, 0, 2 + week, 12).toLocaleDateString(locale, { weekday: "long" })}, ${day}`;
}

// Three languages some browsers have no dates for.
const DAYS = {
  pa: ["ਜਨਵਰੀ ਫ਼ਰਵਰੀ ਮਾਰਚ ਅਪ੍ਰੈਲ ਮਈ ਜੂਨ ਜੁਲਾਈ ਅਗਸਤ ਸਤੰਬਰ ਅਕਤੂਬਰ ਨਵੰਬਰ ਦਸੰਬਰ", "ਐਤਵਾਰ ਸੋਮਵਾਰ ਮੰਗਲਵਾਰ ਬੁੱਧਵਾਰ ਵੀਰਵਾਰ ਸ਼ੁੱਕਰਵਾਰ ਸ਼ਨਿੱਚਰਵਾਰ"],
  or: ["ଜାନୁଆରୀ ଫେବୃଆରୀ ମାର୍ଚ୍ଚ ଅପ୍ରେଲ ମଇ ଜୁନ ଜୁଲାଇ ଅଗଷ୍ଟ ସେପ୍ଟେମ୍ବର ଅକ୍ଟୋବର ନଭେମ୍ବର ଡିସେମ୍ବର", "ରବିବାର ସୋମବାର ମଙ୍ଗଳବାର ବୁଧବାର ଗୁରୁବାର ଶୁକ୍ରବାର ଶନିବାର"],
  ne: ["जनवरी फेब्रुअरी मार्च अप्रिल मे जुन जुलाई अगस्ट सेप्टेम्बर अक्टोबर नोभेम्बर डिसेम्बर", "आइतबार सोमबार मङ्गलबार बुधबार बिहीबार शुक्रबार शनिबार"],
};
const worth = (s) => /[A-Za-z]{2}/.test(s);
function find(s, depth) {
  const whole = exact.get(s) ?? date(s) ?? exact.get(s[0].toLowerCase() + s.slice(1));
  if (whole != null) return whole;
  const two = STOP.test(s);
  for (const p of patterns) {
    if ((p.joiner && !depth) || !s.includes(p.hint)) continue;
    if (!p.whole && two) continue; // a sentence's pattern must not swallow the next one
    if (p.weight <= 6 && s.length > 70) continue;
    const m = p.re.exec(s);
    if (!m) continue;
    const by = {};
    p.order.forEach((k, i) => { by[k] = m[i + 1]; });
    return p.own.replace(/\{\d+\}/g, (k) => (by[k] === undefined ? "" : inner(by[k], depth + 1)));
  }
  return null;
}
/** Two sentences that met on the page, or a list of names: each on its own. */
function pieces(s, depth) {
  const by = /[.?!] (?=[A-Z\ue000-\uf8ff₹\d])/.test(s) ? /((?<=[.?!])\s+(?=[A-Z\ue000-\uf8ff₹\d]))/ : /[,;] /.test(s) ? /([,;] )/ : null;
  if (!by) return null;
  return s.split(by).map((x, i) => (i % 2 ? x : inner(x, depth + 1))).join("");
}
function inner(s, depth) {
  const core = squash(s);
  const edge = /^([\ue000-\uf8ff]+)([\s\S]+)$/.exec(s);
  if (edge) return edge[1] + inner(edge[2], depth);
  if (!worth(core) || depth > 6) return s;
  const own = find(core, depth);
  if (own == null) {
    const parts = pieces(s, depth);
    if (parts == null && misses) misses.parts?.add(core);
    return parts ?? s;
  }
  return /^\s*/.exec(s)[0] + own + /\s*$/.exec(s)[0];
}

/** The same words in the reader's language, or null if there are none for them. */
export function tr(text) {
  if (!worth(text)) return null;
  if (seen.has(text)) return seen.get(text);
  let own = find(squash(text), 0);
  if (own == null && /[.?!] /.test(text)) { const p = pieces(squash(text), 1); if (p != null && (misses || p !== squash(text))) own = p; }
  const out = own == null ? null : /^\s*/.exec(text)[0] + own + /\s*$/.exec(text)[0];
  if (misses) { if (own == null) misses.add(squash(text)); return null; } // the check reads English
  if (seen.size > 5000) seen.clear();
  seen.set(text, out);
  return out;
}

/** Words that sit inside a sentence, not beside it: they are carried into the translation whole. */
export const INLINE = new Set(["b", "strong", "em", "i", "a", "span", "small"]);
const HOLD = 0xe000; // a character no text uses stands for each such piece
export const hold = (i) => String.fromCharCode(HOLD + i);
/** "a\ue000b" to ["a", 0, "b"]. */
export const release = (s) => s.split(/([\ue000-\uf8ff])/).filter((x) => x !== "").map((x) => (/^[\ue000-\uf8ff]$/.test(x) ? x.charCodeAt(0) - HOLD : x));

// ---- the public pages: plain HTML, some of it written by their scripts ----

const ATTRS = ["aria-label", "placeholder", "title", "alt"];
const done = new WeakMap(); // text node -> the words we put there

function run(nodes) {
  if (!nodes.some((x) => x.nodeType === 3 && worth(x.data) && done.get(x) !== x.data)) return;
  const kept = [];
  const text = nodes.map((x) => (x.nodeType === 3 ? x.data : hold(kept.push(x) - 1))).join("");
  let own = tr(text);
  if (own == null) {
    if (kept.length) for (const x of nodes) if (x.nodeType === 3) run([x]);
    return;
  }
  const end = nodes[nodes.length - 1].nextSibling, parent = nodes[0].parentNode;
  for (const x of nodes) if (x.nodeType === 3) x.remove();
  for (const p of release(own)) {
    if (typeof p === "number") { if (kept[p]) parent.insertBefore(kept[p], end); continue; }
    const t = document.createTextNode(p);
    done.set(t, p);
    parent.insertBefore(t, end);
  }
}

function walk(el) {
  if (el.nodeType !== 1 || el.closest("script,style,textarea,svg,[translate=no]")) return;
  for (const a of ATTRS) if (el.hasAttribute(a)) { const own = tr(el.getAttribute(a)); if (own != null) el.setAttribute(a, own); }
  for (const x of [...el.children]) walk(x);
  let group = [];
  for (const x of [...el.childNodes, null]) {
    if (x && (x.nodeType === 3 || (x.nodeType === 1 && INLINE.has(x.localName)))) { group.push(x); continue; }
    if (group.length) run(group);
    group = [];
  }
}

/** Translates the page, and whatever its script writes later. */
export async function page(part) {
  if (lang !== "en" || misses) {
    try {
      const r = await fetch(`/i18n/${part}.${misses ? "hi" : lang}.json`);
      if (r.ok) add(await r.json());
    } catch { /* shown in English */ }
    const all = () => { walk(document.body); const t = tr(document.title); if (t != null) document.title = t; };
    const watch = new MutationObserver((ms) => {
      watch.disconnect();
      for (const m of ms) walk(m.type === "childList" ? m.target : m.target.parentElement ?? document.body);
      const t = tr(document.title); if (t != null && t !== document.title) document.title = t;
      start();
    });
    const start = () => watch.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    all();
    start();
  }
}

/** Fills a <select> with the languages, each in its own script. */
export function picker(select) {
  select.setAttribute("translate", "no");
  select.setAttribute("aria-label", "Language");
  for (const [code, name] of LANGUAGES) { const o = new Option(name, code, code === lang, code === lang); o.lang = code; select.add(o); }
  select.addEventListener("change", () => choose(select.value));
}
