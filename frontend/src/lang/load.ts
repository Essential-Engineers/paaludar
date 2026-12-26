import { add, lang } from "../../../src/paaludar/web/i18n/i18n.js";

const files = import.meta.glob<{ default: Record<string, string> }>("../../../src/paaludar/web/i18n/app.*.json");

/** The dashboard's words for the chosen language; one file, fetched only when it is not English. */
export async function loadWords() {
  const code = window.__untranslated ? "hi" : lang; // the check compares against a full list
  const file = files[`../../../src/paaludar/web/i18n/app.${code}.json`];
  if (file) add((await file()).default);
}
