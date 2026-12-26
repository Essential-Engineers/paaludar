import { choose, lang, LANGUAGES } from "../../../src/paaludar/web/i18n/i18n.js";

/** Every language by its own name. The page opens again in the one chosen. */
export function Languages() {
  return (
    <select className="lang" aria-label="Language" translate="no" value={lang} onChange={(e) => choose(e.target.value)}>
      {LANGUAGES.map(([code, name]) => <option key={code} value={code} lang={code}>{name}</option>)}
    </select>
  );
}
