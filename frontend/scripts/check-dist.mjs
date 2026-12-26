// After `vite build`: the demo bar lives only in assets/demo-*.js, nothing else mentions it, and the
// code a phone downloads first stays small.
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";

const out = new URL("../../src/paaludar/web/app/", import.meta.url).pathname;
const assets = readdirSync(join(out, "assets"));
const fail = (msg) => { console.error(msg); process.exitCode = 1; };

const demo = assets.filter((f) => f.startsWith("demo-"));
if (demo.length !== 1 || !demo[0].endsWith(".js")) fail(`expected one assets/demo-*.js, found: ${demo.join(", ") || "none"}`);
for (const f of ["index.html", ...assets.filter((f) => !f.startsWith("demo-")).map((f) => join("assets", f))]) {
  if (/demo/i.test(readFileSync(join(out, f), "utf8"))) fail(`"demo" appears in ${f}: demo code must stay in assets/demo-*.js`);
}

const BUDGET = 150 * 1024; // gzipped, for the entry page's own scripts and styles
const first = assets.filter((f) => !f.startsWith("demo-") && !/^app\.[a-z]{2}-/.test(f) /* one language's words, fetched when chosen */ && /\.(js|css)$/.test(f));
const size = first.reduce((sum, f) => sum + gzipSync(readFileSync(join(out, "assets", f))).length, 0);
console.log(`first load: ${(size / 1024).toFixed(1)} KB gzipped across ${first.length} files (budget ${BUDGET / 1024} KB)`);
if (size > BUDGET) fail("over the size budget");
if (!process.exitCode) console.log("dist ok: demo code only in", demo[0]);
