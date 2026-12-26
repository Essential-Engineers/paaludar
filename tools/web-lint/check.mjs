// Pulls each page's inline <script> out into out/<page>.js, checks its syntax with node, then
// lints it for undefined names. These pages (landing, buyer tracking) have no build step, so this is
// their only check. The dashboard is in frontend/ and checked by its own lint and build.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const web = join(import.meta.dirname, "../../src/paaludar/web");
const out = join(import.meta.dirname, "out");
rmSync(out, { recursive: true, force: true });
mkdirSync(out);
const files = [];
// A page's plain scripts share one scope; its module scripts are checked as modules, in a file of their own.
const scripts = (html, module) => [...html.matchAll(/<script(?![^>]*\bsrc=)([^>]*)>([\s\S]*?)<\/script>/g)]
  .filter((m) => /type="module"/.test(m[1]) === module).map((m) => m[2]).join("\n;\n");
for (const page of readdirSync(web).filter((f) => f.endsWith(".html"))) {
  const html = readFileSync(join(web, page), "utf8");
  for (const [module, ext] of [[false, ".js"], [true, ".mjs"]]) {
    const code = scripts(html, module);
    if (!code.trim()) continue;
    const file = join(out, page.replace(/\.html$/, ext));
    writeFileSync(file, code);
    execFileSync(process.execPath, ["--check", file], { stdio: "inherit" });
    files.push(file);
  }
}
console.log(`syntax ok: ${files.length} page script(s)`);
execFileSync(process.execPath, [join(import.meta.dirname, "node_modules/eslint/bin/eslint.js"), ...files], { stdio: "inherit", cwd: import.meta.dirname });
