// The browser tests' page, able to list the words on screen that no translation covers:
//   UNTRANSLATED=words.txt npx playwright test
// Names and what people typed are listed too; those stay as they are.
import { appendFileSync } from "node:fs";
import { expect, test as base } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };
const file = process.env.UNTRANSLATED;

export const test = base.extend({
  context: async ({ context }, run) => {
    if (file) {
      const seen = new Set<string>();
      await context.exposeFunction("__miss", (s: string) => { if (!seen.has(s)) { seen.add(s); appendFileSync(file, s + "\n"); } });
      await context.addInitScript(() => {
        const send = (kind: string) => (s: string) => { void (window as unknown as { __miss: (x: string) => void }).__miss(kind + s); };
        window.__untranslated = { add: send(""), parts: { add: send("part: ") } };
      });
    }
    await run(context);
  },
});
export { expect };
