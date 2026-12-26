// The translations: every {0} kept and no number added (an amount must never change), and how many sentences
// have none. A sentence with no translation is shown in English, so that is a note, not a failure.
import { readdirSync, readFileSync } from "node:fs";
import { extract } from "./i18n-extract.mjs";

const dir = new URL("../../src/paaludar/web/i18n/", import.meta.url).pathname;
const marks = (s) => [...new Set(s.match(/\{\d+\}/g))].sort().join();
const found = extract();
const need = { app: [...found.app, ...found.server], site: found.site, demo: found.demo };
const figures = (s) => s.replace(/\{\d+\}/g, " ").replace(/,/g, "").match(/\d+/g) ?? [];
let without = 0;
for (const f of readdirSync(dir).filter((x) => x.endsWith(".json"))) {
  const words = JSON.parse(readFileSync(dir + f, "utf8"));
  for (const [en, own] of Object.entries(words)) if (marks(en) !== marks(own) || !own.trim()) { console.error(`${f}: "${en}" and "${own}" have different {parts}`); process.exitCode = 1; }
  for (const [en, own] of Object.entries(words)) if (figures(own).some((x) => !figures(en).includes(x))) { console.error(`${f}: "${own}" has a number that "${en}" does not`); process.exitCode = 1; }
  const missing = need[f.split(".")[0]].filter((s) => !(s in words) && s.length < 400);
  without += missing.length;
  if (process.argv[2] === f) console.log(missing.join("\n"));
}
if (!process.exitCode) console.log(`translations ok: ${without} sentences to translate (node scripts/check-i18n.mjs app.kn.json lists one file's)`);
