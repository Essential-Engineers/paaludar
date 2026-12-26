export interface Band {
  id: string;
  name: string;
  whole: number; // her share: the width of the threads
  made: number;
  taken?: number; // accepted by the buyer
  pace?: number; // where the work should be by now, shown only when it is behind
  none?: boolean; // pieces nobody is making yet
  text: string; // in words, under it
}

const pct = (x: number, whole: number) => `${whole ? Math.min(100, Math.max(0, (x / whole) * 100)) : 0}%`;

/** An order as one length of cloth: a width of threads for each share, woven up as pieces are made.
 *  The list under it says the same in words, so to a screen reader this is one picture. */
export function Cloth({ bands, label }: { bands: Band[]; label: string }) {
  const shown = bands.filter((b) => b.whole > 0);
  if (!shown.length) return null;
  const has = { taken: shown.some((b) => b.taken), pace: shown.some((b) => b.pace), none: shown.some((b) => b.none) };
  return (
    <div className={`cloth panel${shown.length > 6 ? " many" : ""}`}>
      <div className="loom" role="img" aria-label={label}>
        {shown.map((b) => (
          <div key={b.id} className={`band${b.none ? " none" : ""}`} style={{ flexGrow: b.whole }} title={`${b.name}: ${b.text}`}>
            <div className="threads">
              {b.made > 0 && <i className="weft" style={{ height: `max(3px, ${pct(b.made, b.whole)})` }} />}
              {!!b.taken && <i className="weft taken" style={{ height: pct(b.taken, b.whole) }} />}
              {!!b.pace && <i className="pace" style={{ bottom: pct(b.pace, b.whole) }} />}
            </div>
            <div className="band-text"><b>{b.name}</b><span>{b.text}</span></div>
          </div>
        ))}
      </div>
      <ul className="cloth-key" aria-hidden="true">
        {has.taken && <li><i className="weft taken" />Accepted by the buyer</li>}
        <li><i className="weft" />Made</li>
        <li><i className="threads" />Still to make</li>
        {has.none && <li><i className="none-key" />No group yet</li>}
        {has.pace && <li><i className="pace" />Should be here by now</li>}
      </ul>
    </div>
  );
}
