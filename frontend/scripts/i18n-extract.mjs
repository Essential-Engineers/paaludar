// Finds the words the app can put on a screen: the dashboard's JSX and strings, the public pages, and
// the sentences and refusals the server writes. {0}, {1} stand for the parts that change.
import { readdirSync, readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { Parser } from "htmlparser2";
import ts from "typescript";

const root = new URL("../..", import.meta.url).pathname;
const INLINE = new Set(["b", "strong", "em", "i", "a", "span", "small"]); // the same list as src/paaludar/web/i18n/i18n.js
const SKIP_ATTR = new Set(["className", "type", "name", "id", "style", "role", "href", "htmlFor", "value", "key", "inputMode", "pattern", "autoComplete",
  "accept", "d", "viewBox", "fill", "stroke", "tone", "method", "target", "rel", "src", "aria-labelledby", "aria-live", "aria-current", "strokeLinecap", "strokeLinejoin"]);
const words = (s) => /[A-Za-z]{2}/.test(s.replace(/\{\d+\}/g, ""));
const human = (s) => words(s) && !/^[a-z0-9_.:/?=&#{}-]+$/.test(s) && !/^[/#.]|^\w+\/|[<>]|px|rgba?\(|var\(--|^M\d/.test(s) && !/^[A-Z][a-z]+-[A-Z]/.test(s);
const jsxText = (t) => t.split(/\r?\n/).map((l, i, a) => (i ? l.trimStart() : l)).map((l, i, a) => (i < a.length - 1 ? l.trimEnd() : l)).filter(Boolean).join(" ");
const ENTITY = { apos: "'", "#39": "'", quot: '"', amp: "&", nbsp: "\u00a0", rsquo: "’" };
const jsxEntities = (t) => t.replace(/&(apos|#39|quot|amp|nbsp|rsquo);/g, (_, name) => ENTITY[name]); // one pass, so nothing is decoded twice

const SPOKEN = ["aria-label", "placeholder", "alt", "title"];
/** Markup, or a piece of it from a script (its changing parts already {n}). `asPage` leaves drawings out and reads the page's scripts too. */
export function fromHtml(markup, asPage = false) {
  const out = new Set();
  const add = (s) => { let i = 0; const t = s.replace(/\{(\d+|x)\}/g, () => `{${i++}}`).replace(/\s+/g, " ").trim(); if (human(t)) out.add(t); };
  // The sentence being read, then one entry for each inline element open inside it.
  let open = [""], skip = 0, script = null;
  const end = () => { add(open.join("")); open = [""]; };
  const skipped = (name) => name === "script" || name === "style" || (asPage && name === "svg");
  const parser = new Parser({
    onopentag(name, attribs) {
      if (skipped(name)) { skip++; if (name === "script") script = ""; }
      if (skip) return;
      for (const a of SPOKEN) if (attribs[a]) add(attribs[a]);
      if (INLINE.has(name)) open.push(""); else end();
    },
    ontext(text) { if (script !== null) script += text; else if (!skip) open[open.length - 1] += text; },
    onclosetag(name, implied) {
      if (skipped(name)) {
        skip--;
        if (script !== null && asPage) fromTs(script, "page.js").forEach((x) => out.add(x));
        script = null;
      } else if (skip) return;
      else if (!INLINE.has(name)) end();
      else if (open.length > 1) {
        const inner = open.pop(), whole = open.length === 1 && !implied; // only the outermost element stands as {n}
        if (whole) add(inner);
        open[open.length - 1] += whole ? "{x}" : inner;
      }
    },
  });
  parser.end(markup);
  end();
  return out;
}

export function fromTs(text, file) {
  const out = new Set();
  const add = (s) => {
    if (/<\/?[a-z]/.test(s)) { fromHtml(s).forEach((x) => out.add(x)); return; }
    const t = s.replace(/\s+/g, " ").trim(); if (human(t)) out.add(t);
  };
  const src = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.JS);
  const tag = (n) => (ts.isJsxElement(n) ? n.openingElement.tagName : n.tagName).getText();
  const breaks = (n) => { // does an expression put a block or a component here?
    let b = false;
    const see = (x) => { if (b) return; if (ts.isJsxElement(x) || ts.isJsxSelfClosingElement(x)) { b = !INLINE.has(tag(x)); return; } if (ts.isJsxFragment(x)) { b = true; return; } ts.forEachChild(x, see); };
    see(n); return b;
  };
  const kids = (children) => {
    let run = "", i = 0;
    const end = () => { add(run); run = ""; i = 0; };
    for (const c of children) {
      if (ts.isJsxText(c)) run += jsxEntities(jsxText(c.text));
      else if (ts.isJsxExpression(c)) {
        if (!c.expression) continue;
        if (ts.isStringLiteral(c.expression)) run += c.expression.text;
        else if (breaks(c.expression)) end(); else run += `{${i++}}`;
      } else if (!ts.isJsxFragment(c) && INLINE.has(tag(c))) run += `{${i++}}`;
      else end();
    }
    end();
  };
  const visit = (n) => {
    if (ts.isImportDeclaration(n) || ts.isTypeNode(n)) return;
    if (ts.isJsxAttribute(n) && (SKIP_ATTR.has(n.name.getText()) || n.name.getText().startsWith("data-"))) return;
    if (ts.isJsxElement(n) || ts.isJsxFragment(n)) kids(n.children);
    if (ts.isTemplateExpression(n)) { let s = n.head.text; n.templateSpans.forEach((x, i) => { s += `{${i}}` + x.literal.text; }); add(s); }
    else if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) {
      const p = n.parent;
      if (!((ts.isPropertyAssignment(p) && p.name === n) || (ts.isElementAccessExpression(p)))) add(n.text);
    }
    ts.forEachChild(n, visit);
  };
  visit(src);
  return out;
}

const PY = String.raw`
import ast, json, pathlib, re, sys
root = pathlib.Path(sys.argv[1]) / "src/paaludar"
out = {}
def text(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, str): return [n.value]
    if isinstance(n, ast.JoinedStr):
        s, i = "", 0
        for v in n.values:
            if isinstance(v, ast.Constant): s += v.value
            else: s += "{%d}" % i; i += 1
        return [s]
    if isinstance(n, ast.IfExp): return text(n.body) + text(n.orelse)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = text(n.left) or ["{0}"], text(n.right) or ["{0}"]
        return [x + re.sub(r"\{(\d+)\}", lambda m: "{%d}" % (int(m.group(1)) + x.count("{")), y) for x in a for y in b]
    return []
SENT = {"timeline.py", "services.py", "materials.py", "quality.py", "buyer_requests.py", "buyer.py", "access.py", "demo_reader.py", "intake.py", "onboarding.py", "trades.py"}
for f in sorted(root.rglob("*.py")):
    if "ivr" in f.parts or f.name in ("seed.py", "scripts.py", "consent.py"): continue
    tree = ast.parse(f.read_text())
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    inner = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for n in ast.walk(tree):
        got = []
        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("WorkflowError", "HTTPException", "ValueError", "NotAllowed", "Refused"):
            for a in n.args + [k.value for k in n.keywords]: got += text(a)
        elif f.name in SENT and isinstance(n, (ast.Constant, ast.JoinedStr)) and id(n) not in docs and id(n) not in inner: got = [t for t in text(n) if " " in t]
        for t in got: out.setdefault(t, f.name)
print(json.dumps(out))
`;

export function extract() {
  const src = join(root, "frontend/src"), app = new Set(), demo = new Set(), site = new Set(), server = new Set();
  for (const f of readdirSync(src).filter((x) => /\.tsx?$/.test(x) && !["api.ts", "types.ts"].includes(x))) fromTs(readFileSync(join(src, f), "utf8"), f).forEach((s) => app.add(s));
  fromTs(readFileSync(join(src, "demo/main.tsx"), "utf8"), "main.tsx").forEach((s) => demo.add(s));
  for (const p of ["landing", "buyer", "request"]) {
    fromHtml(readFileSync(join(root, `src/paaludar/web/${p}.html`), "utf8"), true).forEach((s) => site.add(s));
  }
  // Words put together from parts, or kept as data, that no reading of the code finds whole.
  const extra = readFileSync(join(root, "frontend/scripts/i18n-extra.txt"), "utf8").split("\n").filter(Boolean);
  const py = JSON.parse(execFileSync("python3", ["-c", PY, root], { encoding: "utf8", maxBuffer: 1 << 24 }));
  for (const [t, f] of Object.entries(py)) if (human(t.replace(/\s+/g, " ").trim())) { server.add(t.replace(/\s+/g, " ").trim()); if (["requests.py", "public.py", "buyer_view.py"].includes(f)) site.add(t.replace(/\s+/g, " ").trim()); }
  // Data, code and templates too loose to be a sentence.
  const loose = new Set(["{0}-IN", "en-IN", "{0} {1} of {2}", "{0} to {1}{2}", "{0}, {1} from {2}", "{0} for {1}{2}", "{0} on {1}.", "{0} {1}", "PUT", "GET", "POST", "note warn"]);
  for (const set of [app, site, demo, server]) for (const s of set) if (loose.has(s) || /^\[|^:|querySelector|PAALUDAR_ENV|&\w+;|[\u0900-\u0fff]|^You are given|^SELECT /.test(s)) set.delete(s);
  for (const s of extra) { app.add(s); site.add(s); }
  for (const set of [app, server]) for (const s of set) if (/demo/i.test(s)) { set.delete(s); demo.add(s); }
  for (const s of app) { demo.delete(s); server.delete(s); }
  return { app: [...app], demo: [...demo], site: [...site], server: [...server] };
}
if (process.argv[1] === new URL(import.meta.url).pathname) {
  const x = extract();
  if (process.argv[2]) console.log(x[process.argv[2]].join("\n")); else for (const k in x) console.log(k, x[k].length, x[k].join(" ").split(/\s+/).length, "words");
}
