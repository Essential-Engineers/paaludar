// React's JSX functions, with one step before them: words on their way to the page are put in the
// reader's language (see src/paaludar/web/i18n/i18n.js). In English nothing is touched. Vite uses
// this in place of react/jsx-runtime, so screens are written in plain English with no calls to make.
import { Fragment, isValidElement, type ElementType, type Key, type ReactNode } from "react";
import { jsx as make, jsxs as makes } from "react/jsx-runtime";
import { active, hold, INLINE, release, tr } from "../../../src/paaludar/web/i18n/i18n.js";

type Props = Record<string, unknown> & { children?: ReactNode };
const ATTRS = ["aria-label", "placeholder", "title", "alt"];
const LEAVE = new Set(["script", "style", "textarea"]);

const inline = (x: unknown) => isValidElement(x) && typeof x.type === "string" && INLINE.has(x.type);
const text = (x: unknown) => typeof x === "string" || typeof x === "number";
const nothing = (x: unknown) => x == null || typeof x === "boolean";

/** A sentence can be in pieces ("Made ", 3, " of ", 5): they are joined, translated as one, and put
 *  back in the first one's place, so what stands beside them keeps its position. */
function sentence(run: ReactNode[]): ReactNode[] {
  if (!run.some((x) => typeof x === "string")) return run;
  const held: ReactNode[] = [];
  const own = tr(run.map((x) => (text(x) ? String(x) : nothing(x) ? "" : hold(held.push(x) - 1))).join(""));
  if (own == null) return held.length ? run.map((x) => (typeof x === "string" ? tr(x) ?? x : x)) : run;
  const parts = release(own).map((x) => (typeof x === "number" ? held[x] : x));
  return [parts.length === 1 ? parts[0] : makes(Fragment, { children: parts }), ...run.slice(1).map(() => null)];
}

function words(xs: ReactNode[]): ReactNode[] {
  const out: ReactNode[] = [];
  let run: ReactNode[] = [];
  const end = () => { if (run.length) out.push(...sentence(run)); run = []; };
  for (const x of xs) {
    if (text(x) || nothing(x) || inline(x)) { run.push(x); continue; }
    end();
    out.push(Array.isArray(x) ? words(x) : x);
  }
  end();
  return out;
}

function own(type: ElementType, props: Props): Props {
  if ((typeof type !== "string" && type !== Fragment) || LEAVE.has(type as string) || props.translate === "no") return props;
  const out: Props = { ...props };
  for (const a of ATTRS) if (typeof props[a] === "string") out[a] = tr(props[a]) ?? props[a];
  const c = props.children;
  if (type === "option" && props.value === undefined && typeof c === "string") out.value = c; // what is sent stays English
  if (typeof c === "string") out.children = tr(c) ?? c;
  else if (Array.isArray(c)) out.children = words(c as ReactNode[]);
  return out;
}

export { Fragment };
export const jsx = (type: ElementType, props: Props, key?: Key) => make(type, active ? own(type, props) : props, key);
export const jsxs = (type: ElementType, props: Props, key?: Key) => makes(type, active ? own(type, props) : props, key);
