// Pulls each page's inline <script> out into out/<page>.js, checks its syntax with node, then
// lints it for undefined names. The pages have no build step, so this is their only check.
// A page with demo blocks is checked twice: as served with PAALUDAR_DEMO=1, and with the blocks cut out
// the way api/main.py dashboard_page does, so the product code never depends on demo code.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const web = join(import.meta.dirname, "../../src/paaludar/web");
const out = join(import.meta.dirname, "out");
rmSync(out, { recursive: true, force: true });
mkdirSync(out);
const files = [];
// keep in step with DEMO_BLOCK in src/paaludar/api/main.py
const DEMO_BLOCK = /(?:<!-- demo -->|\/\* demo \*\/)[\s\S]*?(?:<!-- \/demo -->|\/\* \/demo \*\/)\n?/g;
const scripts = (html) => [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]).join("\n;\n");
for (const page of readdirSync(web).filter((f) => f.endsWith(".html"))) {
  const html = readFileSync(join(web, page), "utf8");
  const variants = { "": html };
  if (html.match(DEMO_BLOCK)) {
    const off = html.replace(DEMO_BLOCK, "");
    if (/demo/i.test(off)) throw new Error(`${page}: "demo" is still in the page with the demo blocks removed`);
    variants[".nodemo"] = off;
  }
  for (const [suffix, text] of Object.entries(variants)) {
    const code = scripts(text);
    if (!code.trim()) continue;
    const file = join(out, page.replace(/\.html$/, `${suffix}.js`));
    writeFileSync(file, code);
    execFileSync(process.execPath, ["--check", file], { stdio: "inherit" });
    files.push(file);
  }
}
console.log(`syntax ok: ${files.length} page script(s)`);
execFileSync(process.execPath, [join(import.meta.dirname, "node_modules/eslint/bin/eslint.js"), ...files], { stdio: "inherit", cwd: import.meta.dirname });
